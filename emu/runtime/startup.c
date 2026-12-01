/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (c) 2026 Riley Porter */
#include <stdint.h>
#include <stdlib.h>
#include "semihost.h"
extern uint32_t __stack_top, __data_load, __data_start, __data_end, __bss_start, __bss_end;
extern void __libc_init_array(void);
extern int main(int, char **);
void *__dso_handle = &__dso_handle;
void _init(void) {}
void _fini(void) {}
__attribute__((noreturn)) void emu_exit(int status) {
    uint32_t arguments[] = {0x20026, (uint32_t)status};
    sh_call(0x20, arguments);
    for (;;) { __asm__ volatile("wfi"); }
}
void _exit(int status) { emu_exit(status); }
void emu_fault(const char *message) {
    sh_call(4, message);
    emu_exit(125);
}
static void hard_fault(void) { emu_fault("emu:fault HardFault\n"); }
static void mem_fault(void) { emu_fault("emu:fault MemManage\n"); }
static void bus_fault(void) { emu_fault("emu:fault BusFault\n"); }
static void usage_fault(void) { emu_fault("emu:fault UsageFault\n"); }
static void unexpected(void) { emu_fault("emu:fault unexpected exception\n"); }
void emu_reset(void) {
    uint32_t *source = &__data_load;
    for (uint32_t *p = &__data_start; p < &__data_end;) *p++ = *source++;
#ifdef EMU_SELFTEST_POISON
    for (uint32_t *p = &__bss_start; p < &__bss_end;) *p++ = 0xa5a5a5a5;
#endif
    for (uint32_t *p = &__bss_start; p < &__bss_end;) *p++ = 0;
#if defined(__ARM_FP) && __ARM_FP != 0
    *(volatile uint32_t *)0xe000ed88 |= 0x00f00000;
    __asm__ volatile("dsb\nisb" ::: "memory");
#endif
    emu_io_init();
    __libc_init_array();
    char **argv;
    int argc = emu_arguments(&argv);
    exit(main(argc, argv));
}
typedef void (*handler)(void);
__attribute__((section(".vectors"), used))
const handler vectors[16] = {
    (handler)&__stack_top, emu_reset, unexpected, hard_fault,
    mem_fault, bus_fault, usage_fault, 0, 0, 0, 0,
    unexpected, unexpected, 0, unexpected, unexpected
};
