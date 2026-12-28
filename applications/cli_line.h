// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

typedef struct {
    char text[96];
    unsigned used;
    bool invalid;
} cli_line_t;

enum line_result { LINE_MORE, LINE_READY, LINE_INVALID };

// Keep an invalid line poisoned until its terminator, including across packets.
static inline enum line_result cli_feed(cli_line_t *line, uint8_t ch)
{
    if (ch == '\r' || ch == '\n') {
        if (!line->used && !line->invalid) return LINE_MORE;
        enum line_result result = line->invalid ? LINE_INVALID : LINE_READY;
        line->text[line->used] = 0;
        line->used = 0;
        line->invalid = false;
        return result;
    }
    if (ch < 32 || ch > 126 || line->used == sizeof(line->text) - 1) {
        line->invalid = true;
    } else {
        line->text[line->used++] = ch;
    }
    return LINE_MORE;
}

static inline bool gpio_parse(const char *args, unsigned *index, bool *output, bool *high)
{
    bool out = !strncmp(args, "out G", 5);
    if (!out && strncmp(args, "in G", 4)) return false;
    const char *pin = args + (out ? 5 : 4);
    if (*pin < '0' || *pin > '7') return false;
    if (out ? (strcmp(pin + 1, " 0") && strcmp(pin + 1, " 1")) : pin[1]) return false;
    *index = *pin - '0';
    *output = out;
    *high = out && pin[2] == '1';
    return true;
}
