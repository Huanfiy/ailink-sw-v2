// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include <stdint.h>

bool trial_failed(uint32_t reset_flags);
bool trial_start(void);
void trial_confirm(void);
void watchdog_feed(void);
