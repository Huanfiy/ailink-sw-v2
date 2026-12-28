// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define CONTROL_PACKET 512

// One owner per image: App aicli thread or bare-metal Boot receiver.
bool control_start(void);
const char *control_uid(void);
uint32_t control_session(void);
uint16_t control_mps(void);
uint16_t control_read(uint8_t packet[CONTROL_PACKET]);
bool control_write(const void *data, uint16_t length);
bool control_idle(void);
_Noreturn void control_restart(bool update);
