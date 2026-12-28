// SPDX-License-Identifier: Apache-2.0
#include <stdint.h>
#include "console.h"

__attribute__((section(".nor_cfg_option"), used))
const uint32_t nor_option[4] = NOR_OPTION;

int main(void)
{
    if (console_init()) {
        console_write("ailink Boot M0: no App handoff yet\r\n");
    }
    for (;;) {}
}
