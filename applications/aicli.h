// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

bool aicli_start(void);
size_t aicli_execute(const char *line, bool invalid, uint32_t session,
                     char *reply, size_t size, bool *reboot);
