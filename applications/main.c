// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include <rthw.h>
#include "aicli.h"
#include "console.h"
#include "image.h"
#include "watchdog.h"
#include "diag.h"
#include "lights.h"

#ifdef AILINK_DEBUG
// Test-only input on J6, never on the target UARTs or aicli.
__attribute__((noinline)) static void fault_leaf(char kind)
{
    switch (kind) {
    case 'i': __asm volatile(".word 0"); break;
    case 'a': RT_ASSERT(0); break;
    case 's': __asm volatile("li sp, 1\n\t.word 0"); __builtin_unreachable();
    case 'o':
        // Corrupt just the marker, not the actual stack or a neighbouring TCB.
        *(volatile uint8_t *)rt_thread_self()->stack_addr = 0;
        break;
    case 'h':
        console_write("HANG\r\n");
        rt_hw_interrupt_disable();
        for (;;) {}
    }
}

__attribute__((noinline)) static void fault_poll(void)
{
    static char cmd[sizeof("!fault i\n") - 1];
    static unsigned count;
    int c;
    while ((c = console_getc()) >= 0) {
        if (c == '!') {
            count = 0;
        }
        if (count < sizeof(cmd)) {
            cmd[count++] = (char)c;
            if (count == sizeof(cmd) && c == '\n' && !rt_memcmp(cmd, "!fault ", sizeof(cmd) - 2)) {
                fault_leaf(cmd[sizeof(cmd) - 2]);
            }
        }
    }
}
#endif

int main(void)
{
    if (!aicli_start()) {
        console_write("App USB init failed\r\n");
        for (;;) {}
    }
    lights_init();
    // Do not depend on the host opening a tty to confirm a valid trial.
    rt_thread_mdelay(10);
    trial_confirm();
    rt_kprintf("READY %s\r\n", build_id);
    for (;;) {
        watchdog_feed();
#ifdef AILINK_DEBUG
        fault_poll();
#endif
        for (unsigned i = 0; i < 10; ++i) {
            diag_tick();
            rt_thread_mdelay(10);
        }
    }
}
