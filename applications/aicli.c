// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include <string.h>
#include "aicli.h"
#include "control.h"
#include "image.h"
#include "user_io.h"
#include "diag.h"

static void gpio_command(const char *args, char *reply, size_t size)
{
    if (!strcmp(args, "get")) {
        rt_snprintf(reply, size, "OK dir=0x%02x level=0x%02x\r\n", user_io_dirs(), user_io_levels());
        return;
    }
    bool output = !strncmp(args, "out G", 5);
    if (!output && strncmp(args, "in G", 4)) {
        strcpy(reply, "ERR args\r\n");
        return;
    }
    const char *pin = args + (output ? 5 : 4);
    if (*pin < '0' || *pin > '7' || (output ? (strcmp(pin + 1, " 0") && strcmp(pin + 1, " 1")) : pin[1])) {
        strcpy(reply, "ERR args\r\n");
        return;
    }
    user_io_set(*pin - '0', output, output && pin[2] == '1');
    strcpy(reply, "OK\r\n");
}

static void respond(const char *line, bool invalid, uint32_t session)
{
    char reply[CONTROL_PACKET];
    bool update = false;
    if (invalid) {
        strcpy(reply, "ERR line\r\n");
    } else if (!strcmp(line, "help")) {
        strcpy(reply, "OK commands=help,info,stat,gpio get/in/out,fw update\r\n");
    } else if (!strncmp(line, "gpio ", 5)) {
        gpio_command(line + 5, reply, sizeof(reply));
    } else if (!strcmp(line, "info")) {
        rt_snprintf(reply, sizeof(reply), "OK board=ailink-v2 uid=%s build=%s\r\n", control_uid(), build_id);
    } else if (!strcmp(line, "stat")) {
        diag_stat(reply, sizeof(reply), -1);
    } else if (!strcmp(line, "stat 0") || !strcmp(line, "stat 1")) {
        diag_stat(reply, sizeof(reply), line[5] - '0');
    } else if (!strcmp(line, "fw update")) {
        strcpy(reply, "OK reboot=boot\r\n");
        update = true;
    } else {
        strcpy(reply, "ERR unknown\r\n");
    }
    while (session == control_session() && !control_idle()) {
        rt_thread_mdelay(1);
    }
    if (session != control_session() || !control_write(reply, strlen(reply)) || !update) {
        return;
    }
    for (int i = 0; i < 500 && !control_idle(); ++i) {
        rt_thread_mdelay(1);
    }
    if (session == control_session() && control_idle()) {
        rt_thread_mdelay(40);
        user_io_release();
        control_restart(true);
    }
}

static void worker(void *arg)
{
    (void)arg;
    uint8_t packet[CONTROL_PACKET];
    char line[96];
    unsigned used = 0;
    bool invalid = false;
    uint32_t session = control_session();
    for (;;) {
        if (session != control_session()) {
            used = 0;
            invalid = false;
            session = control_session();
        }
        unsigned n = control_read(packet);
        if (!n) {
            rt_thread_mdelay(1);
            continue;
        }
        for (unsigned i = 0; i < n; ++i) {
            uint8_t ch = packet[i];
            if (ch == '\n' || ch == '\r') {
                if (used || invalid) {
                    line[used] = 0;
                    respond(line, invalid, session);
                }
                used = 0;
                invalid = false;
            } else if (ch < 32 || ch > 126 || used == sizeof(line) - 1) {
                invalid = true;
            } else {
                line[used++] = ch;
            }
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
