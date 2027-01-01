// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdint.h>

void lights_init(void);
void lights_tick(unsigned activity, uint32_t rgb);
unsigned lights_pads(void);
unsigned lights_frames(void);
unsigned lights_errors(void);
