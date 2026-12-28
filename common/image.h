// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stdint.h>

// One 256-byte page precedes the App payload. Commit this page last on USB update.
typedef struct {
    uint32_t magic;
    uint32_t board;
    uint16_t version;
    uint16_t header_size;
    uint32_t payload_size;
    uint32_t entry;
    char build_id[16];
    uint32_t payload_crc;
    uint8_t reserved[212];
    uint32_t header_crc;
} app_header_t;

_Static_assert(sizeof(app_header_t) == APP_HEADER_SIZE, "App header ABI");
extern const char build_id[17];
uint32_t image_crc32(const void *data, uint32_t length);
const char *header_error(const app_header_t *header);
const char *image_error(const app_header_t *header);
