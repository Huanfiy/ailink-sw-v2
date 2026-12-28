// SPDX-License-Identifier: Apache-2.0
#include <stddef.h>
#include <string.h>
#include "hpm_soc.h"
#include "hpm_uart_drv.h"
#include "image.h"
#ifdef __RTTHREAD__
#include <rtthread.h>
#endif

// Wire format: little-endian fixed fields, 0..512 stack bytes, then CRC32.
typedef struct {
    char magic[4];
    uint16_t version, length;
    char id[16];
    uint32_t cause, detail, pc, value, status;
    uint32_t x[32];
    char context[16];
    uint32_t stack_bytes;
    uint8_t stack[512];
} dump_t;

_Static_assert(offsetof(dump_t, stack) == 192, "dump ABI");
extern char _stack[];

static uint32_t stack_limit(uint32_t sp, char *name)
{
    uint32_t top = (uint32_t)_stack;
    if (sp >= top - 8192 && sp < top) {
#ifdef __RTTHREAD__
        strcpy(name, "irq/startup");
#else
        strcpy(name, "boot");
#endif
        return top;
    }
#ifdef __RTTHREAD__
    // On this single-core port rt_thread_self() is a load, not a kernel lock.
    rt_thread_t t = rt_thread_self();
    if ((uintptr_t)t >= 0x80300 && (uintptr_t)t <= 0xa0000 - sizeof(*t)) {
        _Static_assert(RT_NAME_MAX == sizeof(((dump_t *)0)->context), "thread name ABI");
        memcpy(name, t->parent.name, RT_NAME_MAX);
        uint32_t base = (uint32_t)t->stack_addr;
        if (base >= 0x80300 && base <= sp && base < 0xa0000 &&
            t->stack_size <= 0xa0000 - base && sp < base + t->stack_size) {
            return base + t->stack_size;
        }
    }
#endif
    return sp; // Unknown or damaged SP: keep the registers, never follow it.
}

_Noreturn void fault_report(const uint32_t *regs)
{
    static dump_t dump;
    dump.cause = read_csr(CSR_MCAUSE);
    dump.detail = read_csr(CSR_MDCAUSE);
    dump.pc = read_csr(CSR_MEPC);
    dump.value = read_csr(CSR_MTVAL);
    dump.status = read_csr(CSR_MSTATUS);
    memcpy(dump.magic, "ALD1", 4);
    dump.version = 1;
    memcpy(dump.id, build_id, sizeof(dump.id));
    memcpy(dump.x, regs, sizeof(dump.x));
    const uint32_t sp = regs[2];
    uint32_t available = stack_limit(sp, dump.context) - sp;
    dump.stack_bytes = available < sizeof(dump.stack) ? available : sizeof(dump.stack);
    if (dump.stack_bytes) {
        memcpy(dump.stack, (void *)sp, dump.stack_bytes);
    }
    dump.length = offsetof(dump_t, stack) + dump.stack_bytes;
    uint32_t crc = image_crc32(&dump, dump.length);
    for (unsigned i = 0; i < dump.length + 4U; ++i) {
        uint8_t byte = i < dump.length ? ((uint8_t *)&dump)[i] : ((uint8_t *)&crc)[i - dump.length];
        if (uart_send_byte(HPM_UART0, byte) != status_success) {
            break;
        }
    }
    for (;;) {} // Do not refresh the watchdog or write flash here.
}
