/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (c) 2026 Riley Porter */
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include "semihost.h"
static struct { int handle; off_t offset; } files[32];
static int failure(void) {
    errno = sh_call(0x13, 0);
    if (!errno) errno = EIO;
    return -1;
}
static int valid(int fd) {
    if (fd < 0 || fd >= 32 || files[fd].handle < 0) { errno = EBADF; return 0; }
    return 1;
}
static int open_handle(const char *path, int mode) {
    uintptr_t args[] = {(uintptr_t)path, (uintptr_t)mode, strlen(path)};
    return sh_call(1, args);
}
void emu_io_init(void) {
    for (int i = 0; i < 32; i++) files[i].handle = -1;
    for (int i = 0; i < 3; i++) {
        files[i].handle = open_handle(":tt", i == 0 ? 0 : (i == 1 ? 4 : 8));
        if (files[i].handle < 0) emu_fault("emu:stdio initialization failed\n");
    }
}
int _open(const char *path, int flags, ...) {
    flags &= ~O_BINARY; // byte-preserving host files in both C stdio modes
    int mode, access = flags & O_ACCMODE;
    if (flags & ~(O_ACCMODE | O_CREAT | O_TRUNC | O_APPEND)) { errno = ENOTSUP; return -1; }
    if (access == O_RDONLY && !(flags & (O_CREAT | O_TRUNC | O_APPEND))) mode = 1;
    else if ((access == O_WRONLY || access == O_RDWR) && (flags & O_CREAT) &&
             !!(flags & O_APPEND) != !!(flags & O_TRUNC))
        mode = (flags & O_APPEND ? 9 : 5) + (access == O_RDWR ? 2 : 0);
    else if (access == O_RDWR && !(flags & (O_CREAT | O_TRUNC | O_APPEND))) mode = 3;
    else { errno = ENOTSUP; return -1; }
    int fd;
    for (fd = 3; fd < 32 && files[fd].handle >= 0; fd++) {}
    if (fd == 32) { errno = EMFILE; return -1; }
    int h = open_handle(path, mode);
    if (h < 0) return failure();
    files[fd].handle = h;
    files[fd].offset = 0;
    if (flags & O_APPEND) {
        uintptr_t a[] = {(uintptr_t)h};
        int n = sh_call(0x0c, a);
        if (n < 0) { sh_call(2, a); files[fd].handle = -1; return failure(); }
        files[fd].offset = n;
    }
    return fd;
}
int _close(int fd) {
    if (!valid(fd)) return -1;
    uintptr_t a[] = {(uintptr_t)files[fd].handle};
    if (sh_call(2, a) < 0) return failure();
    files[fd].handle = -1;
    return 0;
}
static int transfer(int fd, void *buffer, size_t count, int op) {
    if (!valid(fd)) return -1;
    if (count > INT_MAX) { errno = EINVAL; return -1; }
    uintptr_t a[] = {(uintptr_t)files[fd].handle, (uintptr_t)buffer, count};
    int remainder = sh_call(op, a);
    if (remainder < 0 || (size_t)remainder > count) return failure();
    size_t done = count - (size_t)remainder;
    if (done > (size_t)(INT_MAX - files[fd].offset)) { errno = EOVERFLOW; return -1; }
    files[fd].offset += done;
    return (int)done;
}
int _write(int fd, const void *p, size_t n) { return transfer(fd, (void *)p, n, 5); }
int _read(int fd, void *p, size_t n) { return transfer(fd, p, n, 6); }
int _isatty(int fd) {
    if (!valid(fd)) return 0;
    uintptr_t a[] = {(uintptr_t)files[fd].handle};
    int result = sh_call(9, a);
    if (result < 0) { failure(); return 0; }
    return result;
}
int _fstat(int fd, struct stat *st) {
    if (!valid(fd)) return -1;
    memset(st, 0, sizeof(*st));
    if (_isatty(fd)) { st->st_mode = S_IFCHR; return 0; }
    uintptr_t a[] = {(uintptr_t)files[fd].handle};
    int n = sh_call(0x0c, a);
    if (n < 0) return failure();
    st->st_mode = S_IFREG; st->st_size = n;
    return 0;
}
off_t _lseek(int fd, off_t offset, int whence) {
    if (!valid(fd)) return -1;
    int64_t target = offset;
    if (whence == 1) target += files[fd].offset;
    else if (whence == 2) {
        uintptr_t a[] = {(uintptr_t)files[fd].handle};
        int n = sh_call(0x0c, a);
        if (n < 0) return failure();
        target += n;
    } else if (whence != 0) { errno = EINVAL; return -1; }
    if (target < 0 || target > INT_MAX) { errno = EINVAL; return -1; }
    uintptr_t a[] = {(uintptr_t)files[fd].handle, (uintptr_t)target};
    if (sh_call(0x0a, a) != 0) return failure();
    return files[fd].offset = (off_t)target;
}
extern char __heap_start, __heap_end;
void *_sbrk(ptrdiff_t increment) {
    static uintptr_t current;
    if (!current) current = (uintptr_t)&__heap_start;
    int64_t next = (int64_t)current + increment;
    if (next < (intptr_t)&__heap_start || next > (intptr_t)&__heap_end) {
        errno = ENOMEM; return (void *)-1;
    }
    void *old = (void *)current; current = (uintptr_t)next; return old;
}
int _getpid(void) { return 1; }
int _kill(int pid, int sig) { (void)pid; (void)sig; errno = ENOSYS; return -1; }
