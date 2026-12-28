/* SPDX-License-Identifier: Apache-2.0 */
/* The SDK and RT-Thread both copy .isr_vector to low ILM. One word within
 * x0-relative reach lets us inspect mcause without trusting SP or mscratch.
 * Hardware disables interrupts on entry. Normal IRQs retain the original ABI. */
.section .isr_vector, "ax"
.balign 4
.global fault_t0
fault_t0: .word 0

#ifdef __RTTHREAD__
.section .text.fault, "ax"
#define VECTOR __wrap_SW_handler
#define NORMAL __real_SW_handler
#else
#define VECTOR __wrap_irq_handler_trap
#define NORMAL __real_irq_handler_trap
#endif
.balign 4
.global VECTOR
.type VECTOR,@function
VECTOR:
    sw t0, %lo(fault_t0)(zero)
    csrr t0, mcause
    bltz t0, 1f
    addi t0, t0, -11
    bnez t0, 2f
1:  lw t0, %lo(fault_t0)(zero)
    j NORMAL

2:  .option push
    .option norelax
    la t0, fault_stack_top
    addi t0, t0, -128
    sw sp, 8(t0)
    mv sp, t0
    sw zero, 0(sp)
    sw ra, 4(sp)
    sw gp, 12(sp)
    sw tp, 16(sp)
    lw t0, %lo(fault_t0)(zero)
    sw t0, 20(sp)
    .irp reg,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
    sw x\reg, (4 * \reg)(sp)
    .endr
    la gp, __global_pointer$
    .option pop
    mv a0, sp
    tail fault_report

.section .bss.fault_stack, "aw", @nobits
.balign 16
.space 2048
fault_stack_top:
