// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stdint.h>

bool probe_start(void);
void probe_event(uint8_t event);
uint16_t probe_execute(const uint8_t *request, uint16_t size, uint8_t *reply, uint16_t mps);
