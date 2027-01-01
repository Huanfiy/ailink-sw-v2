// SPDX-License-Identifier: Apache-2.0
#include "hpm_soc.h"
#include "hpm_clock_drv.h"
#include "hpm_gptmr_drv.h"
#include "hpm_dmav2_drv.h"
#include "hpm_dmamux_drv.h"
#include "lights.h"

#define DIN (1U << 3)
#define RGB_DMA 4
// A pending reload can consume the first DMA word before the timer restarts.
// Row 0 is all no-ops: keep DIN low until the requests are timer-paced.
static uint32_t toggle[1 + 24][4] __attribute__((aligned(32)));
static uint32_t previous = UINT32_MAX;
static unsigned frames, errors;
static bool sending;

void lights_init(void)
{
    // PA03 doubles as BOOT1. Start low only after the boot strap was sampled.
    HPM_GPIO0->DO[GPIO_DO_GPIOA].CLEAR = DIN;
    HPM_GPIO0->DO[GPIO_DO_GPIOA].SET = 3U << 8;
    HPM_GPIO0->DO[GPIO_DO_GPIOY].SET = 3U;
    HPM_PIOC->PAD[IOC_PAD_PY00].FUNC_CTL = PIOC_PY00_FUNC_CTL_SOC_GPIO_Y_00;
    HPM_PIOC->PAD[IOC_PAD_PY01].FUNC_CTL = PIOC_PY01_FUNC_CTL_SOC_GPIO_Y_01;
    HPM_IOC->PAD[IOC_PAD_PY00].FUNC_CTL = IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_IOC->PAD[IOC_PAD_PY01].FUNC_CTL = IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_IOC->PAD[IOC_PAD_PA08].FUNC_CTL = IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_IOC->PAD[IOC_PAD_PA09].FUNC_CTL = IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_IOC->PAD[IOC_PAD_PA03].PAD_CTL = IOC_PAD_PAD_CTL_DS_SET(4);
    HPM_IOC->PAD[IOC_PAD_PA03].FUNC_CTL = IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_GPIO0->OE[GPIO_OE_GPIOY].SET = 3U;
    HPM_GPIO0->OE[GPIO_OE_GPIOA].SET = (3U << 8) | DIN;

    clock_add_to_group(clock_gptmr0, 0);
    clock_set_source_divider(clock_gptmr0, clk_src_pll0_clk1, 5);
    gptmr_channel_config_t timer;
    gptmr_channel_get_default_config(HPM_GPTMR0, &timer);
    timer.enable_cmp_output = false;
    timer.reload = 38; // 120 MHz: 316.7 ns per DMA word, 1.267 us per bit.
    timer.dma_request_event = gptmr_dma_request_on_reload;
    gptmr_channel_config(HPM_GPTMR0, 0, &timer, false);
    dmamux_config(HPM_DMAMUX, RGB_DMA, HPM_DMA_SRC_GPTMR0_0, true);
}

// Called every 10 ms. A timer-paced DMA frame touches only PA03 and leaves
// DIN low for the latch interval. No delay loops or frame-wide IRQ masking.
void lights_tick(unsigned activity, uint32_t rgb)
{
    HPM_GPIO0->DO[GPIO_DO_GPIOY].SET = (~activity) & 3;
    HPM_GPIO0->DO[GPIO_DO_GPIOY].CLEAR = activity & 3;
    HPM_GPIO0->DO[GPIO_DO_GPIOA].SET = ((~activity) & 12) << 6;
    HPM_GPIO0->DO[GPIO_DO_GPIOA].CLEAR = (activity & 12) << 6;
    if (sending) {
        gptmr_stop_counter(HPM_GPTMR0, 0);
        sending = false;
        if (dma_get_remaining_transfer_size(HPM_HDMA, RGB_DMA) || (HPM_GPIO0->DI[GPIO_DI_GPIOA].VALUE & DIN)) {
            dma_disable_channel(HPM_HDMA, RGB_DMA);
            HPM_GPIO0->DO[GPIO_DO_GPIOA].CLEAR = DIN;
            previous = UINT32_MAX;
            ++errors;
            return; // Keep DIN low for the latch interval before retrying next tick.
        }
        ++frames;
    }
    if (previous == rgb) return;
    // The WS2812 expects green, red, blue on the wire.
    uint32_t grb = ((rgb & 0x00ff00) << 8) | ((rgb & 0xff0000) >> 8) | (rgb & 0x0000ff);
    // WS2812B-2020-V6: 0 = HLLL (317/950 ns), 1 = HHLL (633/633 ns).
    for (unsigned i = 0; i < 24; ++i) {
        bool one = grb & (1U << (23 - i));
        uint32_t *bit = toggle[i + 1];
        bit[0] = DIN;
        bit[1] = one ? 0 : DIN;
        bit[2] = one ? DIN : 0;
    }
    dma_handshake_config_t dma = {
        .ch_index = RGB_DMA, .data_width = DMA_TRANSFER_WIDTH_WORD,
        .src = core_local_mem_to_sys_address(0, (uint32_t)toggle), .size_in_byte = sizeof(toggle),
        .dst = (uint32_t)&HPM_GPIO0->DO[GPIO_DO_GPIOA].TOGGLE, .dst_fixed = true,
        .interrupt_mask = DMA_INTERRUPT_MASK_ALL,
    };
    gptmr_channel_reset_count(HPM_GPTMR0, 0);
    sending = dma_setup_handshake(HPM_HDMA, &dma, true) == status_success;
    if (sending) {
        previous = rgb;
        gptmr_start_counter(HPM_GPTMR0, 0);
    } else {
        ++errors;
    }
}

unsigned lights_pads(void)
{
    return (~HPM_GPIO0->DI[GPIO_DI_GPIOY].VALUE & 3) | ((~HPM_GPIO0->DI[GPIO_DI_GPIOA].VALUE >> 6) & 12);
}

unsigned lights_frames(void) { return frames; }
unsigned lights_errors(void) { return errors; }
