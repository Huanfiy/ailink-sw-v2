// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stdint.h>

// Framed aicli transport over CMSIS-DAP ID_DAP_Vendor0 (0x80) on MI_06.
// Bits 4..6 carry a 3-bit rolling sequence tag echoed in responses to drop stale IN packets.
#define AICLI_DAP_REQ_START 0x01U
#define AICLI_DAP_REQ_END   0x02U
#define AICLI_DAP_REQ_NEXT  0x04U
#define AICLI_DAP_SEQ_MASK  0x70U
#define AICLI_DAP_RSP_MORE  0x01U
#define AICLI_DAP_RSP_ERR   0x80U

bool probe_start(void);
void probe_event(uint8_t event);
uint16_t probe_execute(const uint8_t *request, uint16_t size, uint8_t *reply, uint16_t mps,
                       uint32_t session, bool *reboot);
