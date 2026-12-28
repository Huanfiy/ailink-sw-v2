// SPDX-License-Identifier: Apache-2.0
#include "watchdog.h"
#include "console.h"
#include "hpm_soc.h"
#include "hpm_clock_drv.h"
#include "hpm_ewdg_drv.h"
#include "hpm_pdgo_drv.h"
#include "hpm_ppor_drv.h"

// GPR0 is reserved for the explicit update request.
#define TRIAL_GPR 1
#define TRIAL_PENDING 0x54524941U

bool trial_failed(uint32_t reset_flags)
{
    return (reset_flags & ppor_reset_wdog0) &&
           pdgo_read_gpr(HPM_PDGO, TRIAL_GPR) == TRIAL_PENDING;
}

bool trial_start(void)
{
    pdgo_enable_retention_mode(HPM_PDGO);
    pdgo_write_gpr(HPM_PDGO, TRIAL_GPR, TRIAL_PENDING);
    clock_add_to_group(clock_watchdog0, 0);
    ppor_reset_mask_set_source_enable(HPM_PPOR, ppor_reset_wdog0);
    ewdg_config_t cfg;
    ewdg_get_default_config(HPM_EWDG0, &cfg);
    cfg.cnt_src_freq = 32768;
    cfg.ctrl_config.use_lowlevel_timeout = false;
    cfg.ctrl_config.timeout_interrupt_us = 1000000;
    cfg.ctrl_config.timeout_reset_us = 2000000;
    cfg.int_rst_config.enable_timeout_reset = true;
    cfg.enable_watchdog = true;
    return ewdg_init(HPM_EWDG0, &cfg) == status_success;
}

void trial_confirm(void)
{
    pdgo_write_gpr(HPM_PDGO, TRIAL_GPR, 0);
}

void watchdog_feed(void)
{
    if (ewdg_refresh(HPM_EWDG0) != status_success) {
        console_write("EWDG refresh failed\r\n");
        for (;;) {}
    }
}
