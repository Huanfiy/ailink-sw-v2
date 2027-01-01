// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include <string.h>
#include "aicli.h"
#include "control.h"
#include "image.h"
#include "user_io.h"
#include "unit_cert.h"
#include "diag.h"
#include "cli_line.h"
#include "usb.h"

static void gpio_command(const char *args, char *reply, size_t size, uint32_t session)
{
    if (!strcmp(args, "get")) {
        rt_snprintf(reply, size, "OK dir=0x%02x level=0x%02x\r\n", user_io_dirs(), user_io_levels());
        return;
    }
    unsigned index;
    bool output, high;
    if (!gpio_parse(args, &index, &output, &high)) {
        strcpy(reply, "ERR args\r\n");
        return;
    }
    uint32_t irq = board_usb_lock();
    if (session == control_session()) user_io_set(index, output, high);
    board_usb_unlock(irq);
    strcpy(reply, "OK\r\n");
}

static void rgb_command(const char *args, char *reply, size_t size, uint32_t session)
{
    if (!strcmp(args, "get")) {
        diag_rgb_t state = diag_rgb_get();
        rt_snprintf(reply, size, "OK mode=%s rgb=%06X\r\n", state.manual ? "manual" : "auto", state.rgb);
        return;
    }
    diag_rgb_t request = { .manual = strcmp(args, "auto") != 0 };
    if (request.manual && !rgb_parse(args, &request.rgb)) {
        rt_snprintf(reply, size, "ERR args\r\n");
        return;
    }
    diag_rgb_set(session, request);
    rt_snprintf(reply, size, "OK\r\n");
}

static const char *help_usage(const char *cmd)
{
    static const struct {
        const char *name;
        const char *reply;
    } table[] = {
        { "help", "OK usage=help [cmd]\r\n" },
        { "info", "OK usage=info\r\n" },
        { "caps", "OK usage=caps\r\n" },
        { "about", "OK usage=about\r\n" },
        { "cert", "OK usage=cert info | cert read\r\n" },
        { "stat", "OK usage=stat [0|1]\r\n" },
        { "gpio", "OK usage=gpio get | gpio in G0..G7 | gpio out G0..G7 0|1\r\n" },
        { "rgb", "OK usage=rgb get | rgb RRGGBB | rgb auto\r\n" },
        { "fw", "OK usage=fw update\r\n" },
    };
    for (size_t i = 0; i < sizeof(table) / sizeof(table[0]); ++i) {
        if (!strcmp(cmd, table[i].name)) return table[i].reply;
    }
    return "ERR unknown try=help\r\n";
}

size_t aicli_execute(const char *line, bool invalid, uint32_t session,
                     char *reply, size_t size, bool *reboot)
{
    *reboot = false;
    if (invalid) {
        rt_snprintf(reply, size, "ERR line\r\n");
    } else if (!strcmp(line, "help")) {
        rt_snprintf(reply, size, "OK commands=help,info,caps,about,stat,gpio,fw,cert,rgb usage=help <cmd>\r\n");
    } else if (!strncmp(line, "help ", 5)) {
        rt_snprintf(reply, size, "%s", help_usage(line + 5));
    } else if (!strcmp(line, "info")) {
        rt_snprintf(reply, size, "OK board=ailink-v2 uid=%s build=%s\r\n", control_uid(), build_id);
    } else if (!strcmp(line, "caps")) {
        rt_snprintf(reply, size, "OK proto=ailink/1 uart=2 gpio=8 swd=1 cert=1 rgb=1\r\n");
    } else if (!strncmp(line, "cert ", 5)) {
        unit_cert_reply((const uint8_t *)FACTORY_BASE, FACTORY_UNIT_SIZE, line + 5, reply, size);
    } else if (!strcmp(line, "about")) {
        rt_snprintf(reply, size, "OK project=ailink author=huan url=https://ailink.huanfly.com\r\n");
    } else if (!strcmp(line, "stat")) {
        diag_stat(reply, size, -1);
    } else if (!strcmp(line, "stat 0") || !strcmp(line, "stat 1")) {
        diag_stat(reply, size, line[5] - '0');
    } else if (!strncmp(line, "gpio ", 5)) {
        gpio_command(line + 5, reply, size, session);
    } else if (!strncmp(line, "rgb ", 4)) {
        rgb_command(line + 4, reply, size, session);
    } else if (!strcmp(line, "fw update")) {
        // The WS2812 retains its last color across an MCU reset. Release it before the ACK delay.
        diag_rgb_set(session, (diag_rgb_t){0});
        rt_snprintf(reply, size, "OK reboot=boot\r\n");
        *reboot = true;
    } else {
        rt_snprintf(reply, size, "ERR unknown try=help\r\n");
    }
    return strlen(reply);
}

static void respond(const char *line, bool invalid, uint32_t session)
{
    char reply[CONTROL_PACKET];
    bool update = false;
    while (session == control_session() && !control_idle()) {
        rt_thread_mdelay(1);
    }
    if (session != control_session()) return;
    size_t len = aicli_execute(line, invalid, session, reply, sizeof(reply), &update);
    uint32_t irq = board_usb_lock();
    bool queued = session == control_session() && control_write(reply, len);
    board_usb_unlock(irq);
    if (!queued || !update) {
        return;
    }
    for (int i = 0; i < 500 && !control_idle(); ++i) {
        rt_thread_mdelay(1);
    }
    if (session == control_session() && control_idle()) {
        rt_thread_mdelay(40);
        // The ACK committed this reboot. No USB/DMA completion may re-arm a
        // queue between the deinit callbacks and controller shutdown.
        board_usb_lock();
        control_restart(true);
    }
}

static void worker(void *arg)
{
    (void)arg;
    uint8_t packet[CONTROL_PACKET];
    cli_line_t line = {0};
    uint32_t session = 0;
    for (;;) {
        uint32_t irq = board_usb_lock();
        uint32_t current = control_session();
        unsigned n = control_read(packet);
        board_usb_unlock(irq);
        if (session != current) {
            line = (cli_line_t){0};
            session = current;
        }
        if (!n) {
            rt_thread_mdelay(1);
            continue;
        }
        for (unsigned i = 0; i < n && session == control_session(); ++i) {
            enum line_result result = cli_feed(&line, packet[i]);
            if (result != LINE_MORE) respond(line.text, result == LINE_INVALID, session);
        }
    }
}

bool aicli_start(void)
{
    static struct rt_thread thread;
    static rt_align(16) uint8_t stack[4096];
    user_io_init();
    return control_start() &&
           rt_thread_init(&thread, "aicli", worker, RT_NULL, stack, sizeof(stack), 12, 5) == RT_EOK &&
           rt_thread_startup(&thread) == RT_EOK;
}
