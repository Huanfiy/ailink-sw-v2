// SPDX-License-Identifier: Apache-2.0
#include <assert.h>
#include <stdio.h>
#include <setjmp.h>
#include "cli_line.h"
#include "unit_cert.h"
// Include the actual private state machines, not a parallel host implementation.
#include "../../applications/dap/command.c"
#include "../../bootloader/ymodem.c"

static void lines(void)
{
    cli_line_t line = {0};
    unsigned pin;
    bool out, high;
    const char *parts[] = {"out G", "7 1"};
    for (unsigned i = 0; i < 2; ++i)
        for (const char *s = parts[i]; *s; ++s) assert(cli_feed(&line, *s) == LINE_MORE);
    assert(cli_feed(&line, '\r') == LINE_READY);
    assert(gpio_parse(line.text, &pin, &out, &high) && pin == 7 && out && high);
    assert(cli_feed(&line, '\n') == LINE_MORE);
    assert(gpio_parse("in G0", &pin, &out, &high) && !out && !pin);
    assert(!gpio_parse("out G8 0", &pin, &out, &high));
    assert(!gpio_parse("out G0 1 ", &pin, &out, &high));
    assert(!gpio_parse("in G0 0", &pin, &out, &high));

    uint32_t rgb;
    assert(rgb_parse("000000", &rgb) && rgb == 0);
    assert(rgb_parse("FFFFFF", &rgb) && rgb == 0xffffff);
    assert(rgb_parse("01aB9f", &rgb) && rgb == 0x01ab9f);
    assert(!rgb_parse("fff", &rgb) && !rgb_parse("FFFFFF ", &rgb));
    assert(!rgb_parse("0x1234", &rgb) && !rgb_parse("12345g", &rgb));
    assert(rgb == 0x01ab9f);

    for (int i = 0; i < 96; ++i) cli_feed(&line, 'a');
    assert(cli_feed(&line, '\n') == LINE_INVALID);
    cli_feed(&line, 0);
    cli_feed(&line, 'a');
    assert(cli_feed(&line, '\n') == LINE_INVALID);
    for (int i = 0; i < 95; ++i) cli_feed(&line, 'b');
    assert(cli_feed(&line, '\n') == LINE_READY && strlen(line.text) == 95);

    // CAN must poison a pending GPIO command, but not the following line.
    for (const char *s = "gpio out G0 1"; *s; ++s) assert(cli_feed(&line, *s) == LINE_MORE);
    assert(cli_feed(&line, 0x18) == LINE_MORE);
    assert(cli_feed(&line, '\n') == LINE_INVALID);
    for (const char *s = "info"; *s; ++s) assert(cli_feed(&line, *s) == LINE_MORE);
    assert(cli_feed(&line, '\n') == LINE_READY && !strcmp(line.text, "info"));
}

static unsigned vendor_exec_calls;

uint32_t DAP_ProcessCommand(const uint8_t *req, uint8_t *rsp)
{
    (void)req;
    rsp[0] = ID_DAP_Invalid;
    return 1;
}

size_t aicli_execute(const char *line, bool invalid, uint32_t session,
                     char *reply, size_t size, bool *reboot)
{
    (void)session;
    ++vendor_exec_calls;
    *reboot = false;
    if (invalid) return (size_t)snprintf(reply, size, "ERR line\r\n");
    if (!strcmp(line, "info")) {
        return (size_t)snprintf(reply, size,
                                "OK board=ailink-v2 uid=0123456789ABCDEF0123456789ABCDEF build=0123456789abcdef\r\n");
    }
    if (!strcmp(line, "fw update")) {
        *reboot = true;
        return (size_t)snprintf(reply, size, "OK reboot=boot\r\n");
    }
    return (size_t)snprintf(reply, size, "OK echo=%s\r\n", line);
}

static void vendor_packets(void)
{
    uint8_t req[128], rsp[512];
    bool reboot = false;

    // HS (512 B) single-packet request and reply with sequence tag echo.
    req[0] = ID_DAP_Vendor0;
    req[1] = AICLI_DAP_REQ_START | AICLI_DAP_REQ_END | 0x30U;
    memcpy(req + 2, "info", 4);
    uint16_t n = probe_execute(req, 6, rsp, 512, 1, &reboot);
    assert(n > 64 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == 0x30U && !reboot);
    assert(!memcmp(rsp + 2, "OK board=ailink-v2 ", 19));

    // FS (64 B) multi-chunk request (>62 B) and multi-chunk reply (>62 B).
    char long_cmd[81];
    memset(long_cmd, 'x', 80);
    long_cmd[80] = '\0';
    req[0] = ID_DAP_Vendor0;
    req[1] = AICLI_DAP_REQ_START | 0x10U;
    memcpy(req + 2, long_cmd, 62);
    n = probe_execute(req, 64, rsp, 64, 1, &reboot);
    assert(n == 2 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == 0x10U && !reboot);

    req[1] = AICLI_DAP_REQ_END | 0x20U;
    memcpy(req + 2, long_cmd + 62, 18);
    n = probe_execute(req, 20, rsp, 64, 1, &reboot);
    assert(n == 64 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == (AICLI_DAP_RSP_MORE | 0x20U) && !reboot);

    char assembled[128] = {0};
    memcpy(assembled, rsp + 2, 62);
    req[1] = AICLI_DAP_REQ_NEXT | 0x30U;
    n = probe_execute(req, 2, rsp, 64, 1, &reboot);
    assert(n > 2 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == 0x30U && !reboot);
    memcpy(assembled + 62, rsp + 2, n - 2);
    assert(!strncmp(assembled, "OK echo=", 8) && strlen(assembled) == 8 + 80 + 2);

    // Extra NEXT with no remaining reply must fail cleanly and echo seq.
    req[1] = AICLI_DAP_REQ_NEXT | 0x40U;
    n = probe_execute(req, 2, rsp, 64, 1, &reboot);
    assert(n == 2 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == (AICLI_DAP_RSP_ERR | 0x40U));

    // Malformed mid-command packet must reset partial state so later END cannot execute it.
    req[1] = AICLI_DAP_REQ_START | 0x50U;
    memcpy(req + 2, "fw ", 3);
    assert(probe_execute(req, 5, rsp, 64, 1, &reboot) == 2 && rsp[1] == 0x50U);
    req[1] = 0x08U | 0x60U; // unknown reserved flag bit
    n = probe_execute(req, 2, rsp, 64, 1, &reboot);
    assert(n == 2 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == (AICLI_DAP_RSP_ERR | 0x60U));
    req[1] = AICLI_DAP_REQ_END | 0x70U;
    memcpy(req + 2, "update", 6);
    n = probe_execute(req, 8, rsp, 64, 1, &reboot);
    assert(n == 2 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == (AICLI_DAP_RSP_ERR | 0x70U) && !reboot);

    // Embedded newline injection must poison the line and never execute as two commands.
    req[1] = AICLI_DAP_REQ_START | AICLI_DAP_REQ_END;
    memcpy(req + 2, "info\nfw update", 14);
    n = probe_execute(req, 16, rsp, 512, 1, &reboot);
    assert(n == 12 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == 0 && !reboot);
    assert(!memcmp(rsp + 2, "ERR line\r\n", 10));

    // Session change resets in-progress request.
    req[1] = AICLI_DAP_REQ_START;
    memcpy(req + 2, "inf", 3);
    assert(probe_execute(req, 5, rsp, 64, 1, &reboot) == 2 && rsp[1] == 0);
    req[1] = AICLI_DAP_REQ_END;
    memcpy(req + 2, "o", 1);
    n = probe_execute(req, 3, rsp, 64, 2, &reboot);
    assert(n == 2 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == AICLI_DAP_RSP_ERR);

    // fw update commits reboot flag on final chunk.
    req[1] = AICLI_DAP_REQ_START | AICLI_DAP_REQ_END;
    memcpy(req + 2, "fw update", 9);
    n = probe_execute(req, 11, rsp, 512, 2, &reboot);
    assert(n == 18 && rsp[0] == ID_DAP_Vendor0 && rsp[1] == 0 && reboot);
    assert(!memcmp(rsp + 2, "OK reboot=boot\r\n", 16));
}

static void packets(void)
{
    uint8_t block[] = {ID_DAP_TransferBlock, 0, 127, 0, 2};
    assert(fits(block, 5, 512) && !fits(block, 5, 64));
    block[2]++;
    assert(!fits(block, 5, 512));
    uint8_t seq[] = {ID_DAP_SWD_Sequence, 2, 0x80, 8, 0x55};
    assert(fits(seq, 5, 64) && !fits(seq, 4, 64));
    uint8_t wr[] = {ID_DAP_Transfer, 0, 1, 0, 1, 2, 3, 4};
    assert(fits(wr, 8, 64) && !fits(wr, 7, 64));
    uint8_t stamp[11] = {ID_DAP_Transfer, 0, 8};
    memset(stamp + 3, DAP_TRANSFER_TIMESTAMP | DAP_TRANSFER_RnW, 8);
    assert(!fits(stamp, 11, 64) && fits(stamp, 11, 512));
    vendor_packets();
}

static uint8_t image[APP_SIZE], slot[APP_SIZE], reply_code;
static unsigned length, erases, pages, commits;
static bool expect_reboot;
static jmp_buf reboot;

bool app_flash_begin(void) { ++erases; memset(slot, 0xff, sizeof(slot)); return true; }
bool app_flash_page(uint32_t pos, const uint32_t *words)
{
    assert(pos == (++pages * APP_HEADER_SIZE) && pos <= APP_SIZE - APP_HEADER_SIZE);
    memcpy(slot + pos, words, APP_HEADER_SIZE);
    return true;
}
bool app_flash_commit(const app_header_t *header)
{
    assert(!header_error(header) && header->payload_size == length - APP_HEADER_SIZE);
    assert(image_crc32(slot + APP_HEADER_SIZE, header->payload_size) == header->payload_crc);
    memcpy(slot, header, sizeof(*header));
    ++commits;
    return true;
}
uint32_t board_millis(void) { static uint32_t now; return ++now; }
bool control_idle(void) { return true; }
uint16_t control_mps(void) { return 512; }
bool control_write(const void *src, uint16_t count)
{
    assert(count == 1 || count == 2);
    reply_code = *(const uint8_t *)src;
    return true;
}
void console_write(const char *s) { (void)s; }
void console_hex(uint32_t value) { (void)value; }
_Noreturn void control_restart(bool update)
{
    assert(expect_reboot && !update);
    longjmp(reboot, 1);
}

static void packet(unsigned seq, const void *data, unsigned used, unsigned size, int corrupt)
{
    uint8_t raw[1028] = {seq, ~seq};
    memcpy(raw + 2, data, used);
    uint16_t crc = crc16(raw + 2, size);
    raw[size + 2] = crc >> 8;
    raw[size + 3] = crc ^ corrupt;
    reply_code = 0;
    frame(raw, size);
}

static void transfer(void)
{
    char meta[128] = {0};
    int n = snprintf(meta, sizeof(meta), "app.bin%c%u", 0, length);
    assert(crc16((const uint8_t *)"123456789", 9) == 0x31c3);
    assert(!begin((const uint8_t *)"x\00099999999", 11));
    packet(0, meta, n, 128, 0);
    image[4] ^= 1;
    packet(1, image, 1024, 1024, 0);
    assert(reply_code == CAN && !erases);
    image[4] ^= 1;
    packet(0, meta, n, 128, 0);
    packet(1, image, 1024, 1024, 1);
    assert(reply_code == NAK && !erases);
    for (unsigned off = 0, seq = 1; off < length; off += 1024, ++seq) {
        unsigned used = length - off < 1024 ? length - off : 1024;
        packet(seq, image + off, used, 1024, 0);
        assert(reply_code == ACK && !commits);
        if (seq == 1 || seq == 256) {
            unsigned before = pages;
            packet(seq, image + off, used, 1024, 0);
            assert(reply_code == ACK && pages == before);
        }
    }
    end_of_file();
    assert(reply_code == NAK);
    end_of_file();
    assert(reply_code == ACK && erases == 1 && !commits && slot[0] == 0xff);
    expect_reboot = true;
    if (setjmp(reboot) == 0) {
        packet(0, "", 1, 128, 0);
        assert(0 && "expected restart");
    }
    expect_reboot = false;
    assert(commits == 1 && !memcmp(image, slot, length));
}

static void certificate(const char *record)
{
    uint8_t sector[4096];
    char reply[512];
    memset(sector, 0xff, sizeof(sector));
    unit_cert_reply(sector, sizeof(sector), "info", reply, sizeof(reply));
    assert(!strcmp(reply, "OK state=empty\r\n"));
    unit_cert_reply(sector, sizeof(sector), "read", reply, sizeof(reply));
    assert(!strcmp(reply, "ERR empty\r\n"));
    unit_cert_reply(sector, sizeof(sector), "write", reply, sizeof(reply));
    assert(!strcmp(reply, "ERR args\r\n"));
    assert(strlen(record) <= 496);
    memcpy(sector, record, strlen(record));
    unit_cert_reply(sector, sizeof(sector), "info", reply, sizeof(reply));
    assert(!strcmp(reply, "OK state=present format=ailink.unit/1\r\n"));
    unit_cert_reply(sector, sizeof(sector), "read", reply, sizeof(reply));
    assert(!strncmp(reply, "OK cert=", 8) && !strncmp(reply + 8, record, strlen(record)));
    assert(!strcmp(reply + 8 + strlen(record), "\r\n"));
    unit_cert_reply(sector, sizeof(sector), "read", reply, 20);
    assert(!strcmp(reply, "ERR size\r\n"));
    sector[4095] = 0;
    unit_cert_reply(sector, sizeof(sector), "read", reply, sizeof(reply));
    assert(!strcmp(reply, "ERR corrupt\r\n"));
    sector[4095] = 0xff;
    sector[18] = '\n';
    unit_cert_reply(sector, sizeof(sector), "read", reply, sizeof(reply));
    assert(!strcmp(reply, "ERR corrupt\r\n"));
    memset(sector, 'A', sizeof(sector));
    unit_cert_reply(sector, sizeof(sector), "read", reply, sizeof(reply));
    assert(!strcmp(reply, "ERR corrupt\r\n"));
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    certificate(argv[1]);
    length = fread(image, 1, sizeof(image), stdin);
    assert(length > 256 * 1024 && length < APP_SIZE);
    lines();
    packets();
    transfer();
    puts("aicli, DAP packet lengths, YMODEM rejection/retry/wrap/commit: OK");
}
