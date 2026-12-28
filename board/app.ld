/* SPDX-License-Identifier: Apache-2.0 */
/* RT-Thread HPM5301 startup ABI. Only Boot owns the ROM container. */
ENTRY(_start)
MEMORY {
    XIP (rx)  : ORIGIN = _app_entry, LENGTH = _app_limit - _app_entry
    ILM (rwx) : ORIGIN = 0, LENGTH = 128K
    DLM (rw)  : ORIGIN = 0x80300, LENGTH = 128K - 0x300
}

SECTIONS {
    .start : { KEEP(*(.start)) } > XIP
    .text : {
        *(.text .text.* .rodata .rodata.* .srodata .srodata.*)
        KEEP(*(.init .fini))
        . = ALIGN(4);
        KEEP(*(SORT(.rti_fn*)))
        PROVIDE(__preinit_array_start = .);
        KEEP(*(.preinit_array))
        PROVIDE(__preinit_array_end = .);
        PROVIDE(__init_array_start = .);
        KEEP(*(SORT_BY_INIT_PRIORITY(.init_array.*))) KEEP(*(.init_array))
        PROVIDE(__init_array_end = .);
    } > XIP
    .vectors : {
        __vector_ram_start__ = .;
        KEEP(*(.vector_table .isr_vector .isr_vector.*))
        __vector_ram_end__ = .;
    } > ILM AT> XIP
    __vector_load_addr__ = LOADADDR(.vectors);
    .fast : {
        __ramfunc_start__ = .;
        *(.fast .fast.*)
        __ramfunc_end__ = .;
    } > ILM AT> XIP
    __fast_load_addr__ = LOADADDR(.fast);
    .data : {
        __data_start__ = .;
        __global_pointer$ = . + 0x800;
        *(.sdata .sdata.* .data .data.*)
        __data_end__ = .;
    } > DLM AT> XIP
    __data_load_addr__ = LOADADDR(.data);
    .tdata : {
        __thread_pointer = .;
        __tdata_start__ = .; *(.tdata .tdata.*) __tdata_end__ = .;
    } > DLM AT> XIP
    __tdata_load_addr__ = LOADADDR(.tdata);
    .tbss (NOLOAD) : {
        __tbss_start__ = .; *(.tbss .tbss.*) __tbss_end__ = .;
    } > DLM
    .noncacheable.init : {
        __noncacheable_init_start__ = .;
        *(.noncacheable.init .noncacheable.init.*)
        __noncacheable_init_end__ = .;
    } > DLM AT> XIP
    __noncacheable_init_load_addr__ = LOADADDR(.noncacheable.init);
    .bss (NOLOAD) : {
        __bss_start__ = .;
        *(.bss .bss.* .sbss .sbss.* COMMON)
        __bss_end__ = .;
        __noncacheable_bss_start__ = .;
        *(.noncacheable.bss .noncacheable.bss.*)
        __noncacheable_bss_end__ = .;
    } > DLM
    .stack (NOLOAD) : {
        . = ALIGN(16);
        . += 8K;
        _stack = .;
        __rt_rvstack = .;
    } > DLM
    ASSERT(_start == ORIGIN(XIP), "App entry moved")
}
