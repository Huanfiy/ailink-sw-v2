// SPDX-License-Identifier: Apache-2.0
#include "usb.h"
#include "hpm_soc.h"
#include "hpm_clock_drv.h"
#include "hpm_usb_drv.h"
#include "hpm_pdgo_drv.h"
#include "hpm_ppor_drv.h"

#define UPDATE_REQUEST 0x324c4941U

void board_usb_init(char uid[33])
{
    // Only read the factory UUID shadow. No OTP controller transactions.
    for (unsigned i = 0; i < OTP_SOC_UUID_LEN / 4; ++i) {
        uint32_t word = HPM_OTP->SHADOW[OTP_SOC_UUID_IDX + i];
        for (unsigned j = 0; j < 8; ++j) {
            uid[8 * i + 7 - j] = "0123456789ABCDEF"[word & 15];
            word >>= 4;
        }
    }
    uid[32] = 0;
    HPM_IOC->PAD[IOC_PAD_PA24].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK;
    HPM_IOC->PAD[IOC_PAD_PA25].FUNC_CTL = IOC_PAD_FUNC_CTL_ANALOG_MASK;
    clock_add_to_group(clock_usb0, 0);
    usb_phy_using_internal_vbus(HPM_USB0);
    intc_set_irq_priority(IRQn_USB0, 2);
}

uint32_t board_usb_lock(void)
{
    return disable_global_irq(CSR_MSTATUS_MIE_MASK) & CSR_MSTATUS_MIE_MASK;
}

void board_usb_unlock(uint32_t state)
{
    restore_global_irq(state);
}

uint32_t board_millis(void)
{
    return hpm_csr_get_core_cycle() / clock_get_core_clock_ticks_per_ms();
}

bool take_update_request(void)
{
    bool requested = pdgo_read_gpr(HPM_PDGO, 0) == UPDATE_REQUEST;
    pdgo_write_gpr(HPM_PDGO, 0, 0);
    return requested;
}

_Noreturn void board_restart(bool update)
{
    // Give the host a definite disconnect before the other PID appears.
    clock_cpu_delay_ms(120);
    pdgo_enable_retention_mode(HPM_PDGO);
    pdgo_write_gpr(HPM_PDGO, 0, update ? UPDATE_REQUEST : 0);
    ppor_reset_mask_set_source_enable(HPM_PPOR, ppor_reset_software);
    ppor_sw_reset(HPM_PPOR, 1000);
    for (;;) {}
}
