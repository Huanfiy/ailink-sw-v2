// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include "console.h"
#include "hpm_clock_drv.h"
#include "hpm_soc.h"
#include "hpm_mchtmr_drv.h"

#if RTTHREAD_VERSION != RT_VERSION_CHECK(5, 2, 2)
#error "Set RTT_ROOT to RT-Thread v5.2.2"
#endif

static uint32_t tick_cycles;

void rt_hw_console_output(const char *text)
{
    console_write(text);
}

void mchtmr_isr(void)
{
    mchtmr_delay(HPM_MCHTMR, tick_cycles);
    rt_tick_increase();
}

void rt_hw_board_init(void)
{
    if (!console_init()) {
        for (;;) {}
    }
    clock_add_to_group(clock_mchtmr0, 0);
    tick_cycles = clock_get_frequency(clock_mchtmr0) / RT_TICK_PER_SECOND;
    if (!tick_cycles) {
        console_write("MCHTMR clock missing\r\n");
        for (;;) {}
    }
    mchtmr_delay(HPM_MCHTMR, tick_cycles);
    enable_mchtmr_irq();
    rt_components_board_init();
}
