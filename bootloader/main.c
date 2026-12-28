// SPDX-License-Identifier: Apache-2.0
#include "console.h"
#include "control.h"
#include "ymodem.h"
#include "usb.h"
#include "image.h"
#include "watchdog.h"
#include "hpm_soc.h"
#include "hpm_uart_drv.h"
#include "hpm_ppor_drv.h"

__attribute__((section(".nor_cfg_option"), used))
const uint32_t nor_option[4] = NOR_OPTION;

int main(void)
{
    if (!console_init()) {
        for (;;) {}
    }
    uint32_t flags = ppor_reset_get_flags(HPM_PPOR);
    ppor_reset_clear_flags(HPM_PPOR, flags);
    console_write("BOOT ");
    console_write(build_id);
    console_write(" reset=");
    console_hex(flags);
    console_write("\r\n");

    const app_header_t *app = (const app_header_t *)APP_BASE;
    const char *error = take_update_request() ? "update" :
                        trial_failed(flags) ? "trial" : image_error(app);
    if (error) {
        console_write("BOOT recovery=");
        console_write(error);
        console_write("\r\n");
        if (control_start()) {
            console_write("BOOT CDC ready\r\n");
            ymodem_receive();
        }
        for (;;) {}
    }
    if (!trial_start()) {
        console_write("BOOT reject=watchdog\r\n");
        for (;;) {}
    }
    console_write("BOOT jump\r\n");
    if (uart_flush(HPM_UART0) != status_success) {
        for (;;) {}
    }
    disable_global_irq(CSR_MSTATUS_MIE_MASK);
    __asm volatile("csrw mie, zero\n\tfence.i\n\tjr %0" : : "r" (app->entry) : "memory");
    __builtin_unreachable();
}
