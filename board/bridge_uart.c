// SPDX-License-Identifier: Apache-2.0
#include <string.h>
#include "hpm_soc.h"
#include "hpm_clock_drv.h"
#include "hpm_uart_drv.h"
#include "hpm_dmav2_drv.h"
#include "hpm_dmamux_drv.h"
#include "bridge_uart.h"

// HDMA 0/1 = UART3 RX/TX, 2/3 = UART2 RX/TX. DLM is uncached but requires
// a system alias for bus masters. The UART registers are already bus addresses.
static const struct {
    UART_Type *uart;
    clock_name_t clock;
    uint8_t tx, rx, tx_mux, rx_mux;
} hw[] = {
    {HPM_UART3, clock_uart3, IOC_PAD_PB15, IOC_PAD_PB14, HPM_DMA_SRC_UART3_TX, HPM_DMA_SRC_UART3_RX},
    {HPM_UART2, clock_uart2, IOC_PAD_PB08, IOC_PAD_PB09, HPM_DMA_SRC_UART2_TX, HPM_DMA_SRC_UART2_RX},
};
static uint8_t ring[BRIDGE_PORTS][UART_RING] __attribute__((aligned(32)));
static volatile uint32_t base[BRIDGE_PORTS];
static uart_notify_t signal_worker;

SDK_DECLARE_EXT_ISR_M(IRQn_HDMA, bridge_dma_isr)
void bridge_dma_isr(void)
{
    for (unsigned p = 0; p < BRIDGE_PORTS; ++p) {
        unsigned rx = dma_check_transfer_status(HPM_HDMA, p * 2);
        unsigned tx = dma_check_transfer_status(HPM_HDMA, p * 2 + 1);
        if (rx & DMA_CHANNEL_STATUS_TC) {
            base[p] += UART_RING;
        }
        unsigned flags = (tx & DMA_CHANNEL_STATUS_TC) ? UART_SENT : 0;
        if ((rx | tx) & (DMA_CHANNEL_STATUS_ERROR | DMA_CHANNEL_STATUS_ABORT)) {
            flags |= UART_DMA_FAULT;
        }
        if (flags || (rx & DMA_CHANNEL_STATUS_TC)) {
            signal_worker(p, flags | UART_WAKE);
        }
    }
}

SDK_DECLARE_EXT_ISR_M(IRQn_UART3, bridge_uart3_isr)
void bridge_uart3_isr(void)
{
    uart_clear_rxline_idle_flag(HPM_UART3);
    signal_worker(0, UART_QUIET);
}

SDK_DECLARE_EXT_ISR_M(IRQn_UART2, bridge_uart2_isr)
void bridge_uart2_isr(void)
{
    uart_clear_rxline_idle_flag(HPM_UART2);
    signal_worker(1, UART_QUIET);
}

bool bridge_hw_init(uart_notify_t notify)
{
    signal_worker = notify;
    clock_add_to_group(clock_hdma, 0);
    for (unsigned p = 0; p < BRIDGE_PORTS; ++p) {
        clock_add_to_group(hw[p].clock, 0);
        if (clock_get_frequency(clk_pll0clk1) != 600000000U ||
            clock_get_frequency(clk_pll0clk2) != 400000000U) return false;
        dmamux_config(HPM_DMAMUX, p * 2, hw[p].rx_mux, true);
        dmamux_config(HPM_DMAMUX, p * 2 + 1, hw[p].tx_mux, true);
    }
    intc_m_enable_irq_with_priority(IRQn_HDMA, 2);
    intc_m_enable_irq_with_priority(IRQn_UART3, 1);
    intc_m_enable_irq_with_priority(IRQn_UART2, 1);
    return true;
}

void bridge_hw_stop(unsigned p)
{
    // Release the GPIO drivers before switching the pins out of UART mode.
    HPM_GPIO0->OE[GPIO_OE_GPIOB].CLEAR = (1U << (hw[p].tx % 32)) | (1U << (hw[p].rx % 32));
    HPM_IOC->PAD[hw[p].tx].FUNC_CTL = 0;
    HPM_IOC->PAD[hw[p].rx].FUNC_CTL = 0;
    HPM_IOC->PAD[hw[p].rx].PAD_CTL = 0;
    hw[p].uart->IER = 0;
    for (unsigned ch = 2 * p; ch < 2 * p + 2; ++ch) {
        dma_disable_channel(HPM_HDMA, ch);
        dma_clear_transfer_status(HPM_HDMA, ch);
    }
}

// The SDK accepts the first divider within tolerance, e.g. 937500 for
// 921600. Prefer the closest even oversampling ratio, then a higher ratio.
static unsigned divider(unsigned baud, unsigned *osc, unsigned *div)
{
    unsigned selected = 0, best = baud / 40; // reject errors above 2.5%
    for (unsigned ref = 120000000; ref >= 80000000; ref -= 40000000) {
        for (unsigned n = 30; n >= 8; n -= 2) {
            unsigned ticks = baud * n;
            unsigned d = (ref + ticks / 2) / ticks;
            if (!d || d > 65535) continue;
            unsigned rate = (ref + d * n / 2) / (d * n);
            unsigned error = rate > baud ? rate - baud : baud - rate;
            if (error > best || (selected && error == best)) continue;
            selected = ref;
            best = error;
            *osc = n;
            *div = d;
        }
    }
    return selected;
}

uint32_t bridge_hw_config(unsigned p, bridge_line_t line)
{
    UART_Type *uart = hw[p].uart;
    uart_config_t cfg;
    uart_default_config(uart, &cfg);
    unsigned osc = 0, div = 0;
    cfg.src_freq_in_hz = divider(line.baud, &osc, &div);
    if (!cfg.src_freq_in_hz) return 0;
    cfg.baudrate = line.baud;
    cfg.word_length = line.bits - 5;
    cfg.num_of_stop_bits = line.stop;
    cfg.parity = line.parity;
    cfg.dma_enable = true;
    cfg.rxidle_config.detect_enable = true;
    cfg.rxidle_config.idle_cond = uart_rxline_idle_cond_state_machine_idle;
    cfg.rxidle_config.threshold = 20;
#ifdef AILINK_UART_LOOP
    cfg.modem_config.loop_back_en = true;
#endif
    dma_disable_channel(HPM_HDMA, 2 * p);
    clk_src_t source = cfg.src_freq_in_hz == 120000000 ? clk_src_pll0_clk1 : clk_src_pll0_clk2;
    if (clock_set_source_divider(hw[p].clock, source, 5) != status_success ||
        clock_get_frequency(hw[p].clock) != cfg.src_freq_in_hz ||
        uart_init(uart, &cfg) != status_success) return 0;
    uart->LCR |= UART_LCR_DLAB_MASK;
    uart->OSCR = UART_OSCR_OSC_SET(osc);
    uart->DLL = UART_DLL_DLL_SET(div);
    uart->DLM = UART_DLM_DLM_SET(div >> 8);
    unsigned clocks = ((uart->DLM << 8) | uart->DLL) * UART_OSCR_OSC_GET(uart->OSCR);
    uart->LCR &= ~UART_LCR_DLAB_MASK;
    if (!clocks) return 0;
    base[p] = 0;
    dma_handshake_config_t rx = {
        .ch_index = 2 * p, .src = (uint32_t)&uart->RBR, .src_fixed = true,
        .dst = core_local_mem_to_sys_address(0, (uint32_t)ring[p]), .size_in_byte = UART_RING,
        .data_width = DMA_TRANSFER_WIDTH_BYTE, .en_infiniteloop = true,
        .interrupt_mask = DMA_INTERRUPT_MASK_HALF_TC,
    };
    if (dma_setup_handshake(HPM_HDMA, &rx, true) != status_success) return 0;
    uart_clear_rxline_idle_flag(uart);
    uart_enable_irq(uart, uart_intr_rx_line_idle);
#ifndef AILINK_UART_LOOP
    HPM_IOC->PAD[hw[p].rx].PAD_CTL = IOC_PAD_PAD_CTL_PE_MASK | IOC_PAD_PAD_CTL_PS_MASK;
    HPM_IOC->PAD[hw[p].tx].PAD_CTL = IOC_PAD_PAD_CTL_DS_SET(4);
    HPM_IOC->PAD[hw[p].rx].FUNC_CTL = IOC_PAD_FUNC_CTL_ALT_SELECT_SET(2);
    HPM_IOC->PAD[hw[p].tx].FUNC_CTL = IOC_PAD_FUNC_CTL_ALT_SELECT_SET(2);
#endif
    return (cfg.src_freq_in_hz + clocks / 2) / clocks;
}

bool bridge_hw_loop(unsigned p)
{
    return (hw[p].uart->MCR & UART_MCR_LOOP_MASK) != 0;
}

bool bridge_hw_send(unsigned p, const uint8_t *data, unsigned count)
{
    dma_handshake_config_t tx = {
        .ch_index = 2 * p + 1, .src = core_local_mem_to_sys_address(0, (uint32_t)data),
        .dst = (uint32_t)&hw[p].uart->THR, .dst_fixed = true, .size_in_byte = count,
        .data_width = DMA_TRANSFER_WIDTH_BYTE, .interrupt_mask = DMA_INTERRUPT_MASK_HALF_TC,
    };
    return dma_setup_handshake(HPM_HDMA, &tx, true) == status_success;
}

// Called under the USB/IRQ lock. Account for a wrap not yet serviced by HDMA.
uint32_t bridge_hw_head(unsigned p)
{
    unsigned ch = 2 * p;
    uint32_t pending = HPM_HDMA->INTTCSTS & (1U << ch);
    unsigned left = dma_get_remaining_transfer_size(HPM_HDMA, ch);
    if (!pending && (HPM_HDMA->INTTCSTS & (1U << ch))) {
        pending = 1;
        left = dma_get_remaining_transfer_size(HPM_HDMA, ch);
    }
    return base[p] + (pending ? UART_RING : 0) + ((UART_RING - left) & (UART_RING - 1));
}

void bridge_hw_copy(unsigned p, uint32_t offset, uint8_t *buffer, unsigned count)
{
    unsigned start = offset & (UART_RING - 1);
    unsigned first = UART_RING - start;
    if (first > count) first = count;
    memcpy(buffer, &ring[p][start], first);
    if (first != count) memcpy(buffer + first, ring[p], count - first);
}

bool bridge_hw_idle(unsigned p, unsigned *errors)
{
    uint32_t lsr = hw[p].uart->LSR;
    *errors = (lsr >> 1) & 15; // overrun, parity, frame, break (read-to-clear)
    return (lsr & UART_LSR_TEMT_MASK) != 0;
}

// HPM device mode: flush just the IN queue, preserving its USB data toggle.
// Closing/reopening an endpoint resets the toggle behind the host's back.
bool bridge_hw_retract(unsigned ep)
{
    uint32_t bit = 1U << (16 + ep);
    uint32_t start = read_csr(CSR_MCYCLE);
    do {
        HPM_USB0->ENDPTFLUSH = bit;
        while (HPM_USB0->ENDPTFLUSH & bit) {
            if (read_csr(CSR_MCYCLE) - start > 36000) return false;
        }
        if (read_csr(CSR_MCYCLE) - start > 36000) return false;
    } while (HPM_USB0->ENDPTSTAT & bit);
    HPM_USB0->ENDPTCOMPLETE = bit;
    return true;
}
