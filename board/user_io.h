// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stdint.h>

void user_io_init(void);
void user_io_release(void);
void user_io_set(unsigned pin, bool output, bool high);
uint8_t user_io_dirs(void);
uint8_t user_io_levels(void);
