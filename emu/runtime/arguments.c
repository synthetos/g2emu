/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (c) 2026 Riley Porter */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "semihost.h"
/* Protocol: G2A1, little-endian argc, then (byte length, UTF-8 bytes) per argument. */
static char storage[8192];
static char *arguments[65];
static uint32_t word(FILE *f) {
    unsigned char b[4];
    if (fread(b, 1, 4, f) != 4) emu_fault("emu:argv truncated word\n");
    return (uint32_t)b[0] | (uint32_t)b[1]<<8 | (uint32_t)b[2]<<16 | (uint32_t)b[3]<<24;
}
int emu_arguments(char ***argv) {
    FILE *f = fopen("emu-argv.bin", "rb");
    if (!f) emu_fault("emu:argv cannot open transport\n");
    if (word(f) != 0x31413247) emu_fault("emu:argv invalid magic\n");
    uint32_t count = word(f), used = 0;
    if (!count || count > 64) emu_fault("emu:argv invalid count\n");
    for (uint32_t i = 0; i < count; i++) {
        uint32_t n = word(f);
        if (n >= sizeof(storage) - used) emu_fault("emu:argv too large\n");
        arguments[i] = storage + used;
        if (fread(arguments[i], 1, n, f) != n || memchr(arguments[i], 0, n))
            emu_fault("emu:argv invalid payload\n");
        arguments[i][n] = 0;
        used += n + 1;
    }
    if (fgetc(f) != EOF || ferror(f)) emu_fault("emu:argv trailing data\n");
    fclose(f);
    arguments[count] = 0;
    *argv = arguments;
    return (int)count;
}
