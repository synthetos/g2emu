/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (c) 2026 Riley Porter */
/* AN385 has the same 4 MiB executable and data SRAM windows used on AN500. */
ENTRY(emu_reset)
MEMORY {
    EXEC (rx) : ORIGIN = 0, LENGTH = 4M
    DATA (rw) : ORIGIN = 0x20000000, LENGTH = 4M
}
__stack_top = ORIGIN(DATA) + LENGTH(DATA);
__heap_end = __stack_top - 128K;
SECTIONS {
    .vectors : { KEEP(*(.vectors)) } > EXEC
    .text : { *(.text .text.*) *(.rodata .rodata.*) } > EXEC
    .init_array (READONLY) : {
        . = ALIGN(4);
        __preinit_array_start = .; KEEP(*(.preinit_array*)) __preinit_array_end = .;
        __init_array_start = .; KEEP(*(SORT(.init_array.*))) KEEP(*(.init_array)) __init_array_end = .;
        __fini_array_start = .; KEEP(*(SORT(.fini_array.*))) KEEP(*(.fini_array)) __fini_array_end = .;
    } > EXEC
    .ARM.extab : { *(.ARM.extab*) } > EXEC
    .ARM.exidx : { __exidx_start = .; *(.ARM.exidx*) __exidx_end = .; } > EXEC
    .data : {
        . = ALIGN(8); __data_start = .; *(.data .data.*) . = ALIGN(8); __data_end = .;
    } > DATA AT> EXEC
    __data_load = LOADADDR(.data);
    .bss (NOLOAD) : {
        . = ALIGN(8); __bss_start = .; *(.bss .bss.*) *(COMMON) . = ALIGN(8); __bss_end = .;
    } > DATA
    __heap_start = ALIGN(8);
    ASSERT(__heap_start < __heap_end, "static data overlaps reserved stack")
}
