// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define UART_RING 16384U
#define BRIDGE_PORTS 2

typedef struct {
    uint32_t baud;
    uint8_t bits, parity, stop;
} bridge_line_t;

enum { UART_WAKE = 1, UART_SENT = 2, UART_DMA_FAULT = 4, UART_QUIET = 8 };
typedef void (*uart_notify_t)(unsigned port, unsigned flags);

bool bridge_hw_init(uart_notify_t notify);
void bridge_hw_stop(unsigned port);
uint32_t bridge_hw_config(unsigned port, bridge_line_t line);
bool bridge_hw_send(unsigned port, const uint8_t *data, unsigned count);
uint32_t bridge_hw_head(unsigned port);
void bridge_hw_copy(unsigned port, uint32_t offset, uint8_t *buffer, unsigned count);
bool bridge_hw_idle(unsigned port, unsigned *errors);
bool bridge_hw_loop(unsigned port);
bool bridge_hw_retract(unsigned ep);
