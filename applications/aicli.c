// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include <string.h>
#include "aicli.h"
#include "control.h"
#include "image.h"

static void respond(const char *line, bool invalid, uint32_t session)
{
    char reply[160];
    bool update = false;
    if (invalid) {
        strcpy(reply, "ERR line\r\n");
    } else if (!strcmp(line, "help")) {
        strcpy(reply, "OK commands=help,info,stat,fw update\r\n");
    } else if (!strcmp(line, "info")) {
        rt_snprintf(reply, sizeof(reply), "OK board=ailink-v2 uid=%s build=%s\r\n", control_uid(), build_id);
    } else if (!strcmp(line, "stat")) {
        rt_snprintf(reply, sizeof(reply), "OK usb=%s uptime_ms=%u\r\n",
                    control_mps() == 512 ? "HS" : "FS", (unsigned)rt_tick_get_millisecond());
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
    static rt_align(16) uint8_t stack[3072];
    return control_start() &&
           rt_thread_init(&thread, "aicli", worker, RT_NULL, stack, sizeof(stack), 12, 5) == RT_EOK &&
           rt_thread_startup(&thread) == RT_EOK;
}
