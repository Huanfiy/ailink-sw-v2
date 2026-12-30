// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include <string.h>
#include "usbd_core.h"
#include "DAP_config.h"
#include "control.h"
#include "descriptors.h"
#include "probe.h"
#include "usb.h"

// Each endpoint has one active transfer. A second slot lets SWD run while
// the previous reply is in flight. A full DAP packet never gets a CDC ZLP.
typedef struct {
    uint8_t head, tail;
    uint16_t len[DAP_PACKET_COUNT];
} queue_t;
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t rx[DAP_PACKET_COUNT][DAP_PACKET_SIZE];
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t tx[DAP_PACKET_COUNT][DAP_PACKET_SIZE];
static queue_t outq, inq;
static struct rt_event work;
static uint16_t mps;
static bool armed;

static bool full(const queue_t *q)
{
    return (uint8_t)(q->head - q->tail) == DAP_PACKET_COUNT;
}

// Queue metadata is owned by the ISR or by the worker with IRQs masked.
static void arm(void)
{
    if (!mps || armed || full(&outq)) return;
    armed = usbd_ep_start_read(0, DAP_OUT, rx[outq.head % DAP_PACKET_COUNT], mps) == 0;
    if (!armed) {
        mps = 0;
        PORT_OFF();
    }
}

static void send_next(void)
{
    unsigned i = inq.tail % DAP_PACKET_COUNT;
    if (usbd_ep_start_write(0, DAP_IN, tx[i], inq.len[i]) < 0) {
        mps = 0;
        PORT_OFF();
    }
}

static void out_done(uint8_t bus, uint8_t ep, uint32_t length)
{
    (void)bus;
    (void)ep;
    if (!armed || !mps) return;
    armed = false;
    unsigned i = outq.head % DAP_PACKET_COUNT;
    if (length && rx[i][0] == ID_DAP_TransferAbort) {
        DAP_TransferAbort = 1;
    } else if (length) {
        outq.len[i] = length;
        ++outq.head;
        rt_event_send(&work, 1);
    }
    arm();
}

static void in_done(uint8_t bus, uint8_t ep, uint32_t length)
{
    (void)bus;
    (void)ep;
    (void)length;
    if (!mps || inq.tail == inq.head) return;
    if (++inq.tail != inq.head) send_next();
    rt_event_send(&work, 1);
}

void probe_event(uint8_t event)
{
    if (event != USBD_EVENT_CONFIGURED && event != USBD_EVENT_RESET &&
        event != USBD_EVENT_DISCONNECTED && event != USBD_EVENT_DEINIT) return;
    DAP_TransferAbort = 1;
    PORT_OFF();
    armed = false;
    outq.head = outq.tail = inq.head = inq.tail = 0;
    mps = event == USBD_EVENT_CONFIGURED ? usbd_get_ep_mps(0, DAP_OUT) : 0;
    arm();
}

static bool process(uint8_t *request, uint32_t *last_session)
{
    uint32_t state = board_usb_lock();
    if (!mps || outq.head == outq.tail || full(&inq)) {
        board_usb_unlock(state);
        return false;
    }
    uint32_t session = control_session();
    unsigned i = outq.tail++ % DAP_PACKET_COUNT;
    unsigned j = inq.head % DAP_PACKET_COUNT;
    uint16_t size = outq.len[i];
    memcpy(request, rx[i], size);
    arm(); // Accept another command or TransferAbort during the SWD transfer.
    uint16_t limit = mps;
    board_usb_unlock(state);

    if (session != *last_session) {
        DAP_Setup();
        *last_session = session;
    }
    // Connect is the only operation that enables SWCLK. Serialize this short
    // transition with reset; never mask USB or DMA interrupts for SWD traffic.
    bool connect = request[0] == ID_DAP_Connect;
    if (connect) {
        state = board_usb_lock();
        if (session != control_session() || !mps) {
            board_usb_unlock(state);
            return true;
        }
    }
    bool reboot = false;
    uint16_t length = probe_execute(request, size, tx[j], limit, session, &reboot);
    if (!connect) state = board_usb_lock();
    bool queued = session == control_session() && mps;
    if (queued) {
        bool idle = inq.head == inq.tail;
        inq.len[j] = length;
        ++inq.head;
        if (idle) send_next();
    } else {
        PORT_OFF();
    }
    board_usb_unlock(state);
    if (queued && reboot) {
        for (int i = 0; i < 500; ++i) {
            state = board_usb_lock();
            bool done = session != control_session() || !mps || inq.head == inq.tail;
            board_usb_unlock(state);
            if (done) break;
            rt_thread_mdelay(1);
        }
        state = board_usb_lock();
        bool ready = session == control_session() && mps && inq.head == inq.tail;
        board_usb_unlock(state);
        if (ready) {
            rt_thread_mdelay(40);
            state = board_usb_lock();
            if (session == control_session()) control_restart(true);
            board_usb_unlock(state);
        }
    }
    return true;
}

static void worker(void *arg)
{
    (void)arg;
    uint8_t request[DAP_PACKET_SIZE];
    uint32_t last_session = 0;
    for (;;) {
        rt_uint32_t events;
        rt_event_recv(&work, 1, RT_EVENT_FLAG_OR | RT_EVENT_FLAG_CLEAR, RT_WAITING_FOREVER, &events);
        while (process(request, &last_session)) {}
    }
}

bool probe_start(void)
{
    static struct usbd_endpoint in = { .ep_addr = DAP_IN, .ep_cb = in_done };
    static struct usbd_endpoint out = { .ep_addr = DAP_OUT, .ep_cb = out_done };
    static struct rt_thread thread;
    static rt_align(16) uint8_t stack[4096];
    DAP_Setup();
    usbd_add_endpoint(0, &in);
    usbd_add_endpoint(0, &out);
    return rt_event_init(&work, "dap", RT_IPC_FLAG_FIFO) == RT_EOK &&
           rt_thread_init(&thread, "dap", worker, RT_NULL, stack, sizeof(stack), 14, 5) == RT_EOK &&
           rt_thread_startup(&thread) == RT_EOK;
}
