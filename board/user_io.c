// SPDX-License-Identifier: Apache-2.0
#include "hpm_soc.h"
#include "hpm_clock_drv.h"
#include "user_io.h"

// J4.1–4 descend PB13..10; J3.1–4 ascend PA28..31. Never touch the
// neighbouring SWD, LED and UART pins with a whole-port write.
static const uint8_t pads[] = {
    IOC_PAD_PB13, IOC_PAD_PB12, IOC_PAD_PB11, IOC_PAD_PB10,
    IOC_PAD_PA28, IOC_PAD_PA29, IOC_PAD_PA30, IOC_PAD_PA31,
};

void user_io_release(void)
{
    HPM_GPIO0->OE[GPIO_OE_GPIOA].CLEAR = 0xfU << 28;
    HPM_GPIO0->OE[GPIO_OE_GPIOB].CLEAR = 0xfU << 10;
}

void user_io_init(void)
{
    clock_add_to_group(clock_gpio, 0);
    user_io_release();
    for (unsigned i = 0; i < sizeof(pads); ++i) {
        HPM_IOC->PAD[pads[i]].PAD_CTL = IOC_PAD_PAD_CTL_DS_SET(4);
        // ALT0 GPIO, force input on even in output mode (read the actual pad).
        HPM_IOC->PAD[pads[i]].FUNC_CTL = IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    }
}

void user_io_set(unsigned pin, bool output, bool high)
{
    unsigned bank = pads[pin] / 32;
    uint32_t mask = 1U << (pads[pin] % 32);
    if (!output) {
        HPM_GPIO0->OE[bank].CLEAR = mask;
        return;
    }
    if (high) {
        HPM_GPIO0->DO[bank].SET = mask;
    } else {
        HPM_GPIO0->DO[bank].CLEAR = mask;
    }
    HPM_GPIO0->OE[bank].SET = mask;
}

static uint8_t pack(uint32_t a, uint32_t b)
{
    uint8_t bits = a >> 24 & 0xf0;
    for (unsigned i = 0; i < 4; ++i) {
        bits |= ((b >> (13 - i)) & 1U) << i;
    }
    return bits;
}

uint8_t user_io_dirs(void)
{
    return pack(HPM_GPIO0->OE[GPIO_OE_GPIOA].VALUE, HPM_GPIO0->OE[GPIO_OE_GPIOB].VALUE);
}

uint8_t user_io_levels(void)
{
    return pack(HPM_GPIO0->DI[GPIO_DI_GPIOA].VALUE, HPM_GPIO0->DI[GPIO_DI_GPIOB].VALUE);
}
