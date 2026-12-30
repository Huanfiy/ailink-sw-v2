// SPDX-License-Identifier: Apache-2.0
#pragma once

#include "hpm_soc.h"
#include "hpm_clock_drv.h"

#define DAP_SWD 1
#define DAP_JTAG 0
#define DAP_DEFAULT_PORT 1U
#define DAP_DEFAULT_SWJ_CLOCK 1000000U
#define DAP_PACKET_SIZE 512U
#define DAP_PACKET_COUNT 2U
#define SWO_UART 0
#define SWO_MANCHESTER 0
#define SWO_STREAM 0
#define DAP_UART 0
#define DAP_UART_USB_COM_PORT 0
#define CPU_CLOCK clock_get_frequency(clock_cpu0)
#define TIMESTAMP_CLOCK 1000000U
// Account for the fixed GPIO and mcycle polling cost in each SWCLK half-cycle.
#define IO_PORT_WRITE_CYCLES 8U
#define DELAY_SLOW_CYCLES 1U
#include "dap_reference.h"

uint8_t DAP_GetVendorString(char *s);
uint8_t DAP_GetProductString(char *s);
uint8_t DAP_GetSerNumString(char *s);
uint8_t DAP_GetProductFirmwareVersionString(char *s);
uint8_t DAP_GetTargetDeviceVendorString(char *s);
uint8_t DAP_GetTargetDeviceNameString(char *s);
uint8_t DAP_GetTargetBoardVendorString(char *s);
uint8_t DAP_GetTargetBoardNameString(char *s);

// DAP.h defines an Arm-only inline delay. Redirect callers after that header
// so the unused Thumb routine is never emitted. Interrupts may stretch a bit.
#define PIN_DELAY_SLOW(cycles) swd_delay(cycles)
__STATIC_FORCEINLINE void swd_delay(uint32_t cycles)
{
    uint32_t start = read_csr(CSR_MCYCLE);
    while (read_csr(CSR_MCYCLE) - start < cycles) {}
}

static inline uint32_t TIMESTAMP_GET(void)
{
    return hpm_csr_get_core_cycle() / clock_get_core_clock_ticks_per_us();
}

#define SWCLK (1U << 27)
#define SWDIO (1U << 26)
#define NRESET (1U << 10)
#define SWD_DO HPM_GPIO0->DO[GPIO_DO_GPIOA]
#define SWD_OE HPM_GPIO0->OE[GPIO_OE_GPIOA]
#define SWD_DI HPM_GPIO0->DI[GPIO_DI_GPIOA].VALUE
#define SWD_PAD IOC_PAD_PAD_CTL_DS_SET(4)

static inline void PORT_OFF(void)
{
    SWD_OE.CLEAR = SWCLK | SWDIO | NRESET;
    HPM_IOC->PAD[IOC_PAD_PA26].PAD_CTL = SWD_PAD;
}

static inline void DAP_SETUP(void)
{
    clock_add_to_group(clock_gpio, 0);
    PORT_OFF();
    HPM_IOC->PAD[IOC_PAD_PA27].PAD_CTL = SWD_PAD;
    HPM_IOC->PAD[IOC_PAD_PA10].PAD_CTL = SWD_PAD | IOC_PAD_PAD_CTL_OD_MASK;
    // Keep the input path active while driving: DAP_SWJ_Pins samples the pads.
    HPM_IOC->PAD[IOC_PAD_PA27].FUNC_CTL = IOC_PA27_FUNC_CTL_GPIO_A_27 | IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_IOC->PAD[IOC_PAD_PA26].FUNC_CTL = IOC_PA26_FUNC_CTL_GPIO_A_26 | IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    HPM_IOC->PAD[IOC_PAD_PA10].FUNC_CTL = IOC_PA10_FUNC_CTL_GPIO_A_10 | IOC_PAD_FUNC_CTL_LOOP_BACK_MASK;
    SWD_DO.CLEAR = NRESET; // Never drive high. Assert/release using OE only.
}

static inline void PORT_SWD_SETUP(void)
{
    SWD_OE.CLEAR = NRESET;
    SWD_DO.SET = SWCLK | SWDIO;
    HPM_IOC->PAD[IOC_PAD_PA26].PAD_CTL = SWD_PAD | IOC_PAD_PAD_CTL_PE_MASK | IOC_PAD_PAD_CTL_PS_MASK;
    SWD_OE.SET = SWCLK | SWDIO;
}

__STATIC_FORCEINLINE void PIN_SWCLK_TCK_SET(void) { SWD_DO.SET = SWCLK; }
__STATIC_FORCEINLINE void PIN_SWCLK_TCK_CLR(void) { SWD_DO.CLEAR = SWCLK; }
__STATIC_FORCEINLINE void PIN_SWDIO_TMS_SET(void) { SWD_DO.SET = SWDIO; }
__STATIC_FORCEINLINE void PIN_SWDIO_TMS_CLR(void) { SWD_DO.CLEAR = SWDIO; }
__STATIC_FORCEINLINE uint32_t PIN_SWCLK_TCK_IN(void) { return !!(SWD_DI & SWCLK); }
__STATIC_FORCEINLINE uint32_t PIN_SWDIO_TMS_IN(void) { return !!(SWD_DI & SWDIO); }
__STATIC_FORCEINLINE uint32_t PIN_SWDIO_IN(void) { return PIN_SWDIO_TMS_IN(); }
__STATIC_FORCEINLINE void PIN_SWDIO_OUT_DISABLE(void) { SWD_OE.CLEAR = SWDIO; }
// A bus reset can release SWCLK between checking the port and setting OE.
__STATIC_FORCEINLINE void enable_if_connected(uint32_t mask)
{
    uint32_t irq = disable_global_irq(CSR_MSTATUS_MIE_MASK);
    if (SWD_OE.VALUE & SWCLK) SWD_OE.SET = mask;
    restore_global_irq(irq & CSR_MSTATUS_MIE_MASK);
}
__STATIC_FORCEINLINE void PIN_SWDIO_OUT_ENABLE(void) { enable_if_connected(SWDIO); }
__STATIC_FORCEINLINE void PIN_SWDIO_OUT(uint32_t bit)
{
    if (bit & 1U) {
        PIN_SWDIO_TMS_SET();
    } else {
        PIN_SWDIO_TMS_CLR();
    }
}

static inline uint32_t PIN_nRESET_IN(void) { return !!(SWD_DI & NRESET); }
static inline void PIN_nRESET_OUT(uint32_t bit)
{
    if (bit & 1U) {
        SWD_OE.CLEAR = NRESET;
    } else {
        enable_if_connected(NRESET);
    }
}

static inline uint8_t RESET_TARGET(void) { return 0; }
static inline uint32_t PIN_TDI_IN(void) { return 0; }
static inline uint32_t PIN_TDO_IN(void) { return 0; }
static inline uint32_t PIN_nTRST_IN(void) { return 0; }
static inline void PIN_TDI_OUT(uint32_t bit) { (void)bit; }
static inline void PIN_nTRST_OUT(uint32_t bit) { (void)bit; }
static inline void LED_CONNECTED_OUT(uint32_t bit) { (void)bit; }
static inline void LED_RUNNING_OUT(uint32_t bit) { (void)bit; }
