// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

void board_usb_init(char uid[33]);
uint32_t board_usb_lock(void);
void board_usb_unlock(uint32_t state);
uint32_t board_millis(void);
bool take_update_request(void);
_Noreturn void board_restart(bool update);
