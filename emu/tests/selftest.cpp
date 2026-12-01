// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Riley Porter
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstddef>
#include <cerrno>
#include <initializer_list>
static volatile unsigned initialized = 0x12345678;
static volatile unsigned cleared[32];
static unsigned constructor_state;
struct Initializer {
    Initializer() {
        constructor_state = initialized == 0x12345678;
        for (unsigned i = 0; i < 32; ++i) if (cleared[i]) constructor_state = 0;
    }
    ~Initializer() { puts("selftest destructor"); }
} initializer;
extern "C" void *_sbrk(ptrdiff_t);
static int fixture(int argc, char **argv) {
    FILE *in = fopen(argv[1], "rb");
    if (!in) return 40;
    int command = fgetc(in); fclose(in);
    if (command == 'F') return 9;
    const char *out = nullptr, *meta = nullptr;
    for (int i = 2; i + 1 < argc; i += 2) {
        if (!strcmp(argv[i], "--out")) out = argv[i+1];
        else if (!strcmp(argv[i], "--meta")) meta = argv[i+1];
        else if (!strcmp(argv[i], "--setup")) {
            FILE *setup = fopen(argv[i+1], "rb");
            if (!setup) return 41;
            fclose(setup);
        } else if (strcmp(argv[i], "--max-seconds")) return 42;
    }
    if (!out || !meta) return 43;
    for (const char *name : {out, meta}) {
        FILE *f = fopen(name, "wb");
        if (!f) return 44;
        fputs("{\"t\":\"selftest\"}\n", f);
        if (fclose(f)) return 45;
    }
    return 0;
}
int main(int argc, char **argv) {
    if (constructor_state != 1 || initialized != 0x12345678) return 20;
    volatile double a = 1.5, b = 2.0;
    if (a * b != 3.0) return 21;
    if (argc < 2 || argv[argc] != nullptr) return 22;
    if (!strcmp(argv[1], "fault")) __asm__ volatile("udf #0");
    if (!strcmp(argv[1], "timeout")) for (;;) __asm__ volatile("nop");
    if (!strcmp(argv[1], "exit")) { puts("flushed before exit"); return 7; }
    if (strcmp(argv[1], "io")) return fixture(argc, argv);
    FILE *f = fopen("round trip.bin", "w+b");
    if (!f) return 24;
    for (int i = 0; i < argc; ++i) {
        unsigned n = strlen(argv[i]);
        if (fwrite(&n, sizeof(n), 1, f) != 1 || fwrite(argv[i], 1, n, f) != n) return 25;
    }
    if (fflush(f) || fseek(f, 0, SEEK_SET)) return 26;
    for (int i = 0; i < argc; ++i) {
        unsigned n; char data[512];
        if (fread(&n, sizeof(n), 1, f) != 1 || n >= sizeof(data)) return 27;
        if (fread(data, 1, n, f) != n || memcmp(data, argv[i], n)) return 28;
    }
    if (fgetc(f) != EOF || ferror(f) || fclose(f)) return 29;
    f = fopen("round trip.bin", "ab");
    if (!f || fwrite("END", 1, 3, f) != 3 || fclose(f)) return 30;
    f = fopen("round trip.bin", "rb");
    char end[3];
    if (!f || fseek(f, -3, SEEK_END) || fread(end, 1, 3, f) != 3 || memcmp(end, "END", 3)) return 31;
    fclose(f);
    errno = 0;
    if (_sbrk(8 * 1024 * 1024) != (void *)-1 || errno != ENOMEM) return 32;
    void *memory = malloc(1000);
    if (!memory) return 33;
    memset(memory, 0x55, 1000); free(memory);
    if (fopen("absent-file", "rb")) return 34;
    fprintf(stderr, "selftest stderr\n");
    puts("selftest initialized argv io heap float OK");
    return 0;
}
