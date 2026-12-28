// SPDX-License-Identifier: Apache-2.0
#include "console.h"
#include "hpm_clock_drv.h"
#include "hpm_soc.h"
#include "hpm_uart_drv.h"

bool console_init(void)
{
    uart_config_t config;
    HPM_IOC->PAD[IOC_PAD_PA00].FUNC_CTL = IOC_PA00_FUNC_CTL_UART0_TXD;
    HPM_IOC->PAD[IOC_PAD_PA01].FUNC_CTL = IOC_PA01_FUNC_CTL_UART0_RXD;
    clock_add_to_group(clock_uart0, 0);
    uart_default_config(HPM_UART0, &config);
    config.src_freq_in_hz = clock_get_frequency(clock_uart0);
    config.baudrate = 115200;
    return uart_init(HPM_UART0, &config) == status_success;
}

// Keep newlib assertions off stdio and the heap in both images.
_Noreturn void __assert_func(const char *file, int line, const char *func, const char *expr)
{
    (void)line;
    (void)func;
    console_write("assert: ");
    console_write(file);
    console_write(": ");
    console_write(expr);
    console_write("\r\n");
    __builtin_trap();
}

int console_getc(void)
{
    uint8_t byte;
    return uart_try_receive_byte(HPM_UART0, &byte) == status_success ? byte : -1;
}

void console_hex(uint32_t value)
{
    char hex[9] = {0};
    for (unsigned i = 0; i < 8; ++i) {
        hex[7 - i] = "0123456789abcdef"[(value >> (4 * i)) & 15];
    }
    console_write(hex);
}

void console_write(const char *text)
{
    while (*text) {
        if (uart_send_byte(HPM_UART0, *text++) != status_success) {
            break;
        }
    }
}
