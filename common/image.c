// SPDX-License-Identifier: Apache-2.0
#include <stddef.h>
#include "image.h"

// Sealed in the ELF after linking. Boot and App each identify their own symbols.
const char build_id[17] = {0};

uint32_t image_crc32(const void *data, uint32_t length)
{
    const uint8_t *p = data;
    uint32_t crc = UINT32_MAX;
    while (length--) {
        crc ^= *p++;
        for (unsigned i = 0; i < 8; ++i) {
            crc = (crc >> 1) ^ ((0U - (crc & 1U)) & 0xedb88320U);
        }
    }
    return ~crc;
}

const char *header_error(const app_header_t *h)
{
    if (h->magic != APP_MAGIC || h->board != BOARD_ID || h->version != 1 ||
        h->header_size != sizeof(*h)) {
        return "header";
    }
    if (h->entry != APP_BASE + sizeof(*h) || !h->payload_size ||
        h->payload_size > APP_SIZE - sizeof(*h)) {
        return "bounds";
    }
    if (image_crc32(h, offsetof(app_header_t, header_crc)) != h->header_crc) {
        return "header_crc";
    }
    return NULL;
}

const char *image_error(const app_header_t *h)
{
    const char *error = header_error(h);
    if (error) {
        return error;
    }
    if (image_crc32(h + 1, h->payload_size) != h->payload_crc) {
        return "payload_crc";
    }
    return NULL;
}
