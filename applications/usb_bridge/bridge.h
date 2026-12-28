// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "bridge_uart.h"

typedef struct {
    bridge_line_t request, line;
    uint32_t actual, out, tx, rx, in, drop, overflow, tx_hwm, rx_hwm;
    uint32_t nak, pause, zlp, retract, dma_err, usb_err, cfg_err, overrun, parity, framing, brk;
    bool reading, dtr, rts, loop;
} bridge_stats_t;

bool bridge_start(void);
void bridge_event(uint8_t event);
void bridge_snapshot(unsigned port, bridge_stats_t *stats);
