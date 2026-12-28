// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

bool console_init(void);
void console_write(const char *text);
void console_hex(uint32_t value);
int console_getc(void);
