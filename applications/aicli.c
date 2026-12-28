// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include <string.h>
#include "aicli.h"
#include "control.h"
#include "image.h"
#include "user_io.h"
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

static void respond(const char *line, bool invalid, uint32_t session)
{
    char reply[CONTROL_PACKET];
    bool update = false;
    while (session == control_session() && !control_idle()) {
        rt_thread_mdelay(1);
    }
    if (session != control_session()) return;
    if (invalid) {
        strcpy(reply, "ERR line\r\n");
    } else if (!strcmp(line, "help")) {
        strcpy(reply, "OK commands=help,info,stat,gpio get/in/out,fw update\r\n");
    } else if (!strncmp(line, "gpio ", 5)) {
        gpio_command(line + 5, reply, sizeof(reply), session);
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
    uint32_t irq = board_usb_lock();
    bool queued = session == control_session() && control_write(reply, strlen(reply));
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
