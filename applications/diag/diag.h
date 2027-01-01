// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    uint32_t rgb;
    bool manual;
} diag_rgb_t;

void diag_rgb_set(uint32_t session, diag_rgb_t request);
diag_rgb_t diag_rgb_get(void);
void diag_tick(void);
void diag_stat(char *dst, size_t size, int index);
