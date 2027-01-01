// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include "control.h"
#include "bridge.h"
#include "diag.h"
#include "lights.h"
#include "usb.h"

// CDC and WebUSB share one override. Only diag_tick drives the LED DMA.
static diag_rgb_t rgb_request;
static uint32_t rgb_session;

void diag_rgb_set(uint32_t session, diag_rgb_t request)
{
    uint32_t irq = board_usb_lock();
    if (session == control_session()) {
        rgb_session = session;
        rgb_request = request;
    }
    board_usb_unlock(irq);
}

diag_rgb_t diag_rgb_get(void)
{
    uint32_t irq = board_usb_lock();
    diag_rgb_t state = rgb_request;
    state.manual = state.manual && rgb_session == control_session();
    uint16_t mps = control_mps();
    board_usb_unlock(irq);
    if (!state.manual) {
        // Blue before enumeration, green at HS, cyan at FS.
        const uint32_t level = 16;
        state.rgb = level * (!mps ? 0x000001 : (mps == 512 ? 0x000100 : 0x000101));
    }
    return state;
}

void diag_tick(void)
{
    static uint32_t last[4];
    static unsigned hold[4];
    unsigned mask = 0;
    for (unsigned i = 0; i < BRIDGE_PORTS; ++i) {
        bridge_stats_t s;
        bridge_snapshot(i, &s);
        for (unsigned j = 0; j < 2; ++j) {
            unsigned k = i * 2 + j;
            uint32_t count = j ? s.rx : s.tx;
            if (last[k] != count) hold[k] = 4;
            last[k] = count;
            if (hold[k]) {
                --hold[k];
                mask |= 1U << k;
            }
        }
    }
    lights_tick(mask, diag_rgb_get().rgb);
}

void diag_stat(char *dst, size_t size, int index)
{
    bridge_stats_t a, b;
    if (index < 0) {
        bridge_snapshot(0, &a);
        bridge_snapshot(1, &b);
        rt_snprintf(dst, size, "OK usb=%s uptime_ms=%u loop=%u led=%u rgb_frames=%u rgb_err=%u "
                    "baud0=%u tx0=%u rx0=%u drop0=%u baud1=%u tx1=%u rx1=%u drop1=%u\r\n",
                    control_mps() == 512 ? "HS" : "FS", (unsigned)rt_tick_get_millisecond(),
                    a.loop | (b.loop << 1), lights_pads(), lights_frames(), lights_errors(),
                    a.actual, a.tx, a.rx, a.drop, b.actual, b.tx, b.rx, b.drop);
        return;
    }
    bridge_snapshot(index, &a);
    rt_snprintf(dst, size, "OK port=%u uart=%u loop=%u baud=%u actual=%u frame=%u%c%s "
                "reading=%u dtr=%u rts=%u out=%u tx=%u rx=%u in=%u drop=%u "
                "tx_hwm=%u rx_hwm=%u nak=%u pause=%u zlp=%u retract=%u overflow=%u "
                "overrun=%u parity=%u framing=%u break=%u dma_err=%u usb_err=%u cfg_err=%u\r\n",
                index, 3 - index, a.loop, a.request.baud, a.actual, a.line.bits,
                "NOEMS"[a.line.parity], a.line.stop == 1 ? "1.5" : (a.line.stop ? "2" : "1"),
                a.reading, a.dtr, a.rts, a.out, a.tx, a.rx, a.in, a.drop,
                a.tx_hwm, a.rx_hwm, a.nak, a.pause, a.zlp, a.retract, a.overflow,
                a.overrun, a.parity, a.framing, a.brk, a.dma_err, a.usb_err, a.cfg_err);
}
