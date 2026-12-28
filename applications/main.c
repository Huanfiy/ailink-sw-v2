// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include "image.h"

int main(void)
{
    // Confirm that the scheduler and timer work, not just that main was reached.
    rt_thread_mdelay(10);
    rt_kprintf("READY %s\r\n", build_id);
    return 0;
}
