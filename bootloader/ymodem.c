// SPDX-License-Identifier: Apache-2.0
#include <string.h>
#include "console.h"
#include "control.h"
#include "flash.h"
#include "usb.h"
#include "ymodem.h"

enum { SOH = 1, STX = 2, EOT = 4, ACK = 6, NAK = 21, CAN = 24, CRC = 'C' };
enum phase { HEADER, DATA, SECOND_EOT, TRAILER };

static struct {
    app_header_t header;
    uint32_t page[APP_HEADER_SIZE / 4];
    uint32_t length, written, block;
    enum phase phase;
} file;

static uint16_t crc16(const uint8_t *p, unsigned size)
{
    uint16_t crc = 0;
    while (size--) {
        crc ^= *p++ << 8;
        for (int i = 0; i < 8; ++i) {
            crc = (crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0);
        }
    }
    return crc;
}

// Block zero carries a filename, a NUL and the exact decimal length. Never
// interpret the filename as a path or a destination address.
static bool begin(const uint8_t *p, unsigned size)
{
    const uint8_t *end = p + size;
    const uint8_t *s = memchr(p, 0, size);
    if (!s || s == p) {
        return false;
    }
    uint32_t length = 0;
    for (++s; s < end && *s >= '0' && *s <= '9'; ++s) {
        length = length * 10 + (*s - '0');
        if (length > APP_SIZE) {
            return false;
        }
    }
    if (s == end || (*s != 0 && *s != ' ') || length <= APP_HEADER_SIZE) {
        return false;
    }
    file.length = length;
    file.written = 0;
    file.block = 1;
    file.phase = DATA;
    return true;
}

static bool append(const uint8_t *p, unsigned size)
{
    if (file.written >= file.length) {
        return false;
    }
    if (size > file.length - file.written) {
        size = file.length - file.written;
    }
    while (size) {
        unsigned used = file.written % APP_HEADER_SIZE;
        unsigned count = APP_HEADER_SIZE - used;
        if (count > size) {
            count = size;
        }
        memcpy((uint8_t *)file.page + used, p, count);
        p += count;
        size -= count;
        file.written += count;
        if (used + count < APP_HEADER_SIZE && file.written < file.length) {
            continue;
        }
        if (file.written == APP_HEADER_SIZE) {
            memcpy(&file.header, file.page, sizeof(file.header));
            if (header_error(&file.header) || file.header.payload_size != file.length - APP_HEADER_SIZE) {
                console_write("YMODEM invalid header\r\n");
                return false;
            }
            if (!app_flash_begin()) {
                console_write("YMODEM flash init/erase failed\r\n");
                return false;
            }
        } else {
            memset((uint8_t *)file.page + used + count, 0xff, APP_HEADER_SIZE - used - count);
            if (!app_flash_page(file.written - used - count, file.page)) {
                console_write("YMODEM page failed at ");
                console_hex(file.written - used - count);
                console_write("\r\n");
                return false;
            }
        }
    }
    ++file.block;
    return true;
}

static bool wait_tx(void)
{
    uint32_t start = board_millis();
    while (!control_idle()) {
        if (!control_mps() || board_millis() - start > 1000) {
            return false;
        }
    }
    return true;
}

static void reply(uint8_t first, uint8_t second)
{
    uint8_t bytes[] = {first, second};
    if (wait_tx()) {
        control_write(bytes, second ? 2 : 1);
    }
}

static void cancel(void)
{
    reply(CAN, CAN);
    file.phase = HEADER;
}

static void frame(const uint8_t *packet, unsigned size)
{
    uint8_t seq = packet[0];
    const uint8_t *p = packet + 2;
    uint16_t crc = ((uint16_t)p[size] << 8) | p[size + 1];
    if ((uint8_t)(seq + packet[1]) != 255 || crc16(p, size) != crc) {
        reply(NAK, 0);
        return;
    }
    if (file.phase == HEADER) {
        if (seq || !begin(p, size)) {
            cancel();
            return;
        }
        reply(ACK, CRC);
    } else if (file.phase == TRAILER) {
        // Require the empty batch terminator before making the image bootable.
        if (seq || *p || !app_flash_commit(&file.header)) {
            console_write("YMODEM commit rejected\r\n");
            cancel();
            return;
        }
        reply(ACK, 0);
        wait_tx();
        console_write("YMODEM committed\r\n");
        uint32_t start = board_millis();
        while (board_millis() - start < 60) {}
        control_restart(false);
    } else if (seq == (uint8_t)(file.block - 1)) {
        // Retransmission after lost ACK, including 255 → 0 rollover.
        reply(ACK, file.block == 1 ? CRC : 0);
    } else if (file.phase != DATA || seq != (uint8_t)file.block || !append(p, size)) {
        cancel();
    } else {
        reply(ACK, 0);
    }
}

static void end_of_file(void)
{
    if (file.phase == HEADER || file.written != file.length) {
        cancel();
    } else if (file.phase == DATA) {
        file.phase = SECOND_EOT;
        reply(NAK, 0);
    } else {
        file.phase = TRAILER;
        reply(ACK, CRC);
    }
}

_Noreturn void ymodem_receive(void)
{
    uint8_t data[CONTROL_PACKET];
    uint8_t packet[2 + 1024 + 2];
    unsigned need = 0, used = 0;
    uint32_t session = 0, last = 0;
    for (;;) {
        uint32_t now = board_millis();
        if (session != control_session()) {
            file.phase = HEADER;
            need = 0;
            session = control_session();
            last = now - 1000;
        }
        if (!control_mps()) {
            continue;
        }
        // A C may be queued for minutes while the port is closed. Measure
        // the next prompt from host consumption, not from queuing the first C.
        unsigned count = control_read(data);
        if (count || (file.phase == HEADER && !control_idle())) {
            last = now;
        } else if (need && now - last >= 1000) {
            need = 0;
            reply(NAK, 0);
            last = now;
        } else if (!need && file.phase == HEADER && now - last >= 1000) {
            if (control_write("C", 1)) {
                last = now;
            }
        } else if (file.phase != HEADER && now - last >= 5000) {
            cancel();
            last = now;
        }
        for (unsigned i = 0; i < count; ++i) {
            uint8_t c = data[i];
            if (need) {
                packet[used++] = c;
                if (used == need) {
                    frame(packet, need - 4);
                    need = 0;
                }
            } else if (c == SOH || c == STX) {
                need = (c == SOH ? 128 : 1024) + 4;
                used = 0;
            } else if (c == EOT) {
                end_of_file();
            } else if (c == CAN) {
                file.phase = HEADER;
            }
        }
    }
}
