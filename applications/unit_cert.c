// SPDX-License-Identifier: Apache-2.0
#include "unit_cert.h"
#include <stdbool.h>
#include <string.h>

#define RECORD_LIMIT 496U
#define PREFIX "ailink.unit/1|"
#define RESPONSE "OK cert="

static const char *inspect(const uint8_t *data, size_t length, const char *args, size_t *used)
{
    bool info = !strcmp(args, "info");
    if (!info && strcmp(args, "read")) return "ERR args\r\n";

    size_t n = 0, fields = 0, last = 0;
    while (n < length && data[n] != 0xff) {
        if (n >= RECORD_LIMIT || data[n] < 0x21 || data[n] > 0x7e) return "ERR corrupt\r\n";
        if (data[n] == '|') {
            if (n == last) return "ERR corrupt\r\n";
            ++fields;
            last = n + 1;
        }
        ++n;
    }
    for (size_t i = n; i < length; ++i) {
        if (data[i] != 0xff) return "ERR corrupt\r\n";
    }
    if (!n) return info ? "OK state=empty\r\n" : "ERR empty\r\n";
    if (n < sizeof(PREFIX) || memcmp(data, PREFIX, sizeof(PREFIX) - 1) || fields != 22 || n - last != 86)
        return "ERR corrupt\r\n";
    *used = n;
    return info ? "OK state=present format=ailink.unit/1\r\n" : NULL;
}

void unit_cert_reply(const uint8_t *sector, size_t length, const char *args, char *reply, size_t size)
{
    size_t n = 0;
    const char *status = inspect(sector, length, args, &n);
    if (!status && size < sizeof(RESPONSE) - 1 + n + 3) status = "ERR size\r\n";
    if (status) {
        if (size > strlen(status)) strcpy(reply, status);
        else if (size) reply[0] = 0;
        return;
    }
    memcpy(reply, RESPONSE, sizeof(RESPONSE) - 1);
    memcpy(reply + sizeof(RESPONSE) - 1, sector, n);
    memcpy(reply + sizeof(RESPONSE) - 1 + n, "\r\n", 3);
}
