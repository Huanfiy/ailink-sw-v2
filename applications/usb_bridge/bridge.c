// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include <string.h>
#include "usbd_core.h"
#include "usbd_cdc_acm.h"
#include "bridge.h"
#include "usb.h"

#define SLOTS 16U
#define IN_BYTES 512U
#define IDLE_MS 20U
#define STALL_MS 100U

enum in_state { FREE, PROBE, DATA, ZLP };
static const bridge_line_t initial = {115200, 8, 0, 0};

typedef struct {
    struct rt_thread thread;
    struct rt_event wake;
    rt_align(16) uint8_t stack[3072];
    bridge_stats_t stats;
    bridge_line_t next;
    unsigned index, ep, mps, session;
    // OUT slots are owned by USB, then TX DMA, until completion advances tail.
    uint32_t head, tail, change_at;
    uint16_t lengths[SLOTS];
    unsigned tx_slots, tx_bytes;
    bool armed, sent, fault, configuring, running, close_hint;
    // RX DMA runs independently of host reads. Keep the USB buffer immutable
    // from submission until completion (or a confirmed endpoint flush).
    uint32_t seen, consumed, submitted, last_in, first_byte;
    bool quiet, paused;
    unsigned pending;
    enum in_state in;
} port_t;

static port_t ports[BRIDGE_PORTS];
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t out_buf[BRIDGE_PORTS][SLOTS * 512];
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t in_buf[BRIDGE_PORTS][IN_BYTES];

static void notify(unsigned port, unsigned flags)
{
    port_t *p = &ports[port];
    if ((flags & UART_SENT) && p->tx_slots) p->sent = true;
    if (flags & UART_QUIET) p->quiet = true;
    if (flags & UART_DMA_FAULT) p->fault = true;
    rt_event_send(&p->wake, UART_WAKE);
}

static void arm_out(port_t *p)
{
    if (p->armed || !p->mps || p->paused || p->head - p->tail == SLOTS) return;
    uint8_t *buf = out_buf[p->index] + (p->head % SLOTS) * p->mps;
    p->armed = usbd_ep_start_read(0, p->ep, buf, p->mps) == 0;
    if (!p->armed) ++p->stats.usb_err;
}

static void out_done(uint8_t bus, uint8_t ep, uint32_t count)
{
    (void)bus;
    port_t *p = &ports[ep - 1];
    if (!p->armed) return;
    p->armed = false;
    if (count) {
        p->lengths[p->head++ % SLOTS] = count;
        p->stats.out += count;
        unsigned used = p->head - p->tail;
        if (used > p->stats.tx_hwm) p->stats.tx_hwm = used;
        if (used == SLOTS) ++p->stats.nak;
    }
    arm_out(p);
    if (!p->tx_slots) notify(p->index, UART_WAKE);
}

static bool submit(port_t *p, enum in_state kind, unsigned count)
{
    if (usbd_ep_start_write(0, 0x80 | p->ep, count ? in_buf[p->index] : NULL, count) < 0) {
        ++p->stats.usb_err;
        return false;
    }
    p->submitted = rt_tick_get();
    p->in = kind;
    p->pending = count;
    return true;
}

static void in_done(uint8_t bus, uint8_t ep, uint32_t count)
{
    (void)bus;
    port_t *p = &ports[(ep & 0x7f) - 1];
    if (!p->mps || p->in == FREE) return;
    p->last_in = rt_tick_get();
    if (!p->stats.reading) {
        // Do not replay data accumulated before the first IN token.
        unsigned head = bridge_hw_head(p->index);
        p->stats.rx += head - p->seen;
        p->stats.drop += head - p->consumed;
        p->consumed = p->seen = head;
        p->stats.reading = true;
    }
    p->stats.in += count;
    p->in = FREE;
    if (count && count % p->mps == 0 && submit(p, ZLP, 0)) {
        ++p->stats.zlp;
        return;
    }
    notify(p->index, UART_WAKE);
}

static bool same(bridge_line_t a, bridge_line_t b)
{
    return a.baud == b.baud && a.bits == b.bits && a.parity == b.parity && a.stop == b.stop;
}

void usbd_cdc_acm_set_line_coding(uint8_t bus, uint8_t intf, struct cdc_line_coding *line)
{
    (void)bus;
    if (intf != 0 && intf != 2) return;
    port_t *p = &ports[intf / 2];
    bridge_line_t req = {line->dwDTERate, line->bDataBits, line->bParityType, line->bCharFormat};
    p->stats.request = req;
    if (req.baud < 300 || req.baud > 10000000 || req.bits < 5 || req.bits > 8 ||
        req.parity > 4 || req.stop > 2 || (req.stop && (req.stop == 1) != (req.bits == 5))) {
        ++p->stats.cfg_err;
        return;
    }
    p->next = req;
    p->configuring = !same(req, p->stats.line);
    p->change_at = p->head;
    notify(p->index, UART_WAKE);
}

void usbd_cdc_acm_get_line_coding(uint8_t bus, uint8_t intf, struct cdc_line_coding *line)
{
    (void)bus;
    bridge_line_t cfg = intf < 4 ? ports[intf / 2].stats.line : initial;
    line->dwDTERate = cfg.baud;
    line->bDataBits = cfg.bits;
    line->bParityType = cfg.parity;
    line->bCharFormat = cfg.stop;
}

void usbd_cdc_acm_set_dtr(uint8_t bus, uint8_t intf, bool dtr)
{
    (void)bus;
    if (intf >= 4) return;
    port_t *p = &ports[intf / 2];
    if (p->stats.dtr && !dtr) p->close_hint = true;
    p->stats.dtr = dtr;
    notify(p->index, UART_WAKE);
}

void usbd_cdc_acm_set_rts(uint8_t bus, uint8_t intf, bool rts)
{
    (void)bus;
    if (intf < 4) ports[intf / 2].stats.rts = rts;
}

void bridge_event(uint8_t event)
{
    if (event != USBD_EVENT_CONFIGURED && event != USBD_EVENT_RESET &&
        event != USBD_EVENT_DISCONNECTED && event != USBD_EVENT_DEINIT) return;
    for (unsigned i = 0; i < BRIDGE_PORTS; ++i) {
        port_t *p = &ports[i];
        ++p->session;
        bridge_hw_stop(i);
        p->running = p->armed = p->sent = p->fault = p->close_hint = false;
        p->head = p->tail = p->tx_slots = p->change_at = 0;
        p->seen = p->consumed = 0;
        p->in = FREE;
        p->stats.reading = p->stats.dtr = p->stats.rts = false;
        p->stats.request = p->stats.line = initial;
        p->paused = p->quiet = p->configuring = false;
        p->mps = event == USBD_EVENT_CONFIGURED ? usbd_get_ep_mps(0, p->ep) : 0;
        if (p->mps) notify(i, UART_WAKE);
    }
}

static void pump_tx(port_t *p, bool idle)
{
    if (p->sent) {
        p->sent = false;
        p->tail += p->tx_slots;
        p->stats.tx += p->tx_bytes;
        p->tx_slots = 0;
    }
    if (p->tx_slots) return;
    if (!p->running || (p->configuring && p->change_at == p->tail)) {
        if (p->running && !idle) return; // TEMT, not just DMA complete
        if (p->running) {
            uint32_t head = bridge_hw_head(p->index);
            p->stats.rx += head - p->seen;
            p->seen = head;
        }
        p->stats.drop += p->seen - p->consumed;
        p->seen = p->consumed = 0;
        bridge_line_t next = p->configuring ? p->next : p->stats.line;
        p->configuring = false;
        unsigned actual = bridge_hw_config(p->index, next);
        if (actual) {
            p->stats.line = next;
        } else {
            ++p->stats.cfg_err;
            actual = bridge_hw_config(p->index, p->stats.line);
        }
        p->stats.actual = actual;
        p->stats.loop = bridge_hw_loop(p->index);
        p->running = actual != 0;
        if (!p->running) return;
    }
    arm_out(p);
    unsigned limit = p->configuring ? p->change_at : p->head;
    if (p->tail == limit) return;
    // Coalesce consecutive full OUT packets; never cross the storage wrap.
    unsigned slot = p->tail % SLOTS;
    unsigned count = 1, bytes = p->lengths[slot];
    while (slot + count < SLOTS && p->tail + count != limit && bytes == count * p->mps) {
        bytes += p->lengths[slot + count++];
    }
    if (bridge_hw_send(p->index, out_buf[p->index] + slot * p->mps, bytes)) {
        p->tx_slots = count;
        p->tx_bytes = bytes;
    } else {
        ++p->stats.dma_err;
    }
}

static void pump(port_t *p)
{
    uint32_t irq = board_usb_lock();
    if (!p->mps) {
        board_usb_unlock(irq);
        return;
    }
    unsigned errors = 0;
    bool idle = !p->running || bridge_hw_idle(p->index, &errors);
    if (errors & 1) ++p->stats.overrun;
    if (errors & 2) ++p->stats.parity;
    if (errors & 4) ++p->stats.framing;
    if (errors & 8) ++p->stats.brk;
    if (p->fault) {
        ++p->stats.dma_err;
        bridge_hw_stop(p->index);
        p->fault = p->sent = p->running = false;
        p->tail += p->tx_slots;
        p->tx_slots = 0;
    }
    pump_tx(p, idle);
    if (!p->running) {
        board_usb_unlock(irq);
        return;
    }
    uint32_t now = rt_tick_get();
    if (p->close_hint || (p->in != FREE && now - p->submitted >= STALL_MS)) {
        p->close_hint = false;
        if (p->in == DATA || p->in == ZLP) {
            if (!bridge_hw_retract(p->ep)) {
                ++p->stats.usb_err;
                board_usb_unlock(irq);
                return;
            }
            ++p->stats.retract;
            p->stats.drop += p->pending;
            p->in = FREE;
        }
        p->stats.reading = false;
    }
    uint32_t head = bridge_hw_head(p->index);
    if (p->seen == p->consumed) p->first_byte = now;
    p->stats.rx += head - p->seen;
    p->seen = head;
    unsigned avail = head - p->consumed;
    if (!p->stats.reading) {
        p->stats.drop += avail;
        p->consumed = head;
        avail = 0;
    } else if (avail > UART_RING) {
        ++p->stats.overflow;
        p->stats.drop += avail;
        p->consumed = head;
        avail = 0;
    }
    if (avail > p->stats.rx_hwm) p->stats.rx_hwm = avail;
    // Leave room for all already accepted TX packets when the host stalls.
    // This bounds a local echo backlog; an external UART without RTS can overrun.
    if (!p->paused && avail >= UART_RING / 4 && p->in != FREE) {
        p->paused = true;
        ++p->stats.pause;
    } else if (p->paused && avail < UART_RING / 8) {
        p->paused = false;
        arm_out(p);
    }
    if (!avail) p->quiet = false;
    if (p->in != FREE || !avail) {
        if (p->in == FREE && (!p->stats.reading || now - p->last_in >= IDLE_MS)) submit(p, PROBE, 0);
        board_usb_unlock(irq);
        return;
    }
    // Coalesce while bytes are arriving. RX idle flushes a short packet;
    // a tick deadline also covers a missed idle edge.
    unsigned count = avail > p->mps ? p->mps : avail;
    if (!p->quiet && now - p->first_byte < 2) {
        count -= count % p->mps;
        if (!count) {
            board_usb_unlock(irq);
            return;
        }
    }
    if (count == avail) p->quiet = false;
    unsigned session = p->session;
    uint32_t offset = p->consumed;
    board_usb_unlock(irq);
    bridge_hw_copy(p->index, offset, in_buf[p->index], count);
    irq = board_usb_lock();
    // DMA was still producing during memcpy. If it lapped us, the next pump
    // counts the overflow; never publish a mixture of two ring generations.
    if (session == p->session && bridge_hw_head(p->index) - offset <= UART_RING &&
        submit(p, DATA, count)) p->consumed += count;
    board_usb_unlock(irq);
}

static void worker(void *arg)
{
    port_t *p = arg;
    for (;;) {
        rt_uint32_t events;
        // IDLE handles short bursts; one tick bounds service during continuous RX.
        rt_event_recv(&p->wake, UART_WAKE, RT_EVENT_FLAG_OR | RT_EVENT_FLAG_CLEAR, 1, &events);
        pump(p);
    }
}

bool bridge_start(void)
{
    static struct usbd_endpoint out[BRIDGE_PORTS], in[BRIDGE_PORTS];
    for (unsigned i = 0; i < BRIDGE_PORTS; ++i) {
        port_t *p = &ports[i];
        p->index = i;
        p->ep = i + 1;
        p->stats.line = p->stats.request = initial;
        out[i] = (struct usbd_endpoint){ .ep_addr = p->ep, .ep_cb = out_done };
        in[i] = (struct usbd_endpoint){ .ep_addr = 0x80 | p->ep, .ep_cb = in_done };
        usbd_add_endpoint(0, &out[i]);
        usbd_add_endpoint(0, &in[i]);
        const char *name = i ? "uart2" : "uart3";
        if (rt_event_init(&p->wake, name, RT_IPC_FLAG_FIFO) != RT_EOK ||
            rt_thread_init(&p->thread, name, worker, p, p->stack, sizeof(p->stack), 8, 5) != RT_EOK ||
            rt_thread_startup(&p->thread) != RT_EOK) return false;
    }
    return bridge_hw_init(notify);
}

void bridge_snapshot(unsigned port, bridge_stats_t *stats)
{
    uint32_t irq = board_usb_lock();
    *stats = ports[port].stats;
    board_usb_unlock(irq);
}
