/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (c) 2026 Riley Porter */
#pragma once
#include <stdint.h>
static inline int sh_call(int operation, const void *parameters) {
    register int r0 __asm__("r0") = operation;
    register const void *r1 __asm__("r1") = parameters;
    __asm__ volatile("bkpt 0xab" : "+r"(r0) : "r"(r1) : "memory", "cc");
    return r0;
}
__attribute__((noreturn)) void emu_exit(int status);
__attribute__((noreturn)) void emu_fault(const char *message);
void emu_io_init(void);
int emu_arguments(char ***argv);
