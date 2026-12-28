// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdbool.h>
#include "image.h"

// The updater has no arbitrary-address or Boot write API.
bool app_flash_begin(void);
bool app_flash_page(uint32_t offset, const uint32_t *words);
bool app_flash_commit(const app_header_t *header);
