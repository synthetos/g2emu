<!-- SPDX-License-Identifier: GPL-2.0-only -->
<!-- Copyright (c) 2026 Riley Porter -->
# Cortex-M simulator runner

This runs an **ARM build of a host-style simulator**, not a production board image.
Supported machines are `mps2-an500` / Cortex-M7 and `mps2-an385` / Cortex-M3. The runtime contains no firmware symbols,
pins, scheduler or motion constants. The firmware owns its ARM source list, math wraps,
arithmetic flags, timing profile and recording format. Nothing here flashes hardware.

## Installed prerequisites and self-test

Python 3.11+, QEMU with `mps2-an500`, and an Arm GNU bare-metal C/C++ toolchain with
newlib must already be installed. No command installs system packages. Tested with
QEMU 11.1.2 and Arm GNU 13.2.Rel1. Select the compiler explicitly:

```sh
python3 -m unittest discover -s emu/tests -v
python3 emu/selftest.py --cc "$HOME/opt/arm-gnu-toolchain-13.2.Rel1-x86_64-arm-none-eabi/bin/arm-none-eabi-gcc" --output runs/emu-selftest
```

Output directories must not exist. The self-test builds an ELF, then verifies data
copying, BSS clearing (deliberately poisoned first in the self-test build only), C++
constructors/destructors, floating-point use, argv including spaces/quotes/empty/Unicode/newline
arguments, file read/write/seek/append, bounded heap failure, stderr, exit status,
HardFault reporting, timeout, immutable replay, malformed transport rejection, and
single-program/corpus orchestration. The deliberately failing corpus prints one failure;
the self-test passes only if that failure propagates and the other programs still run.
Its small fixture adapter is a runtime test, not a motion simulator or recording reference.

The build manifest and commands, ELF, run manifests and all outputs remain under the
requested directory. Check `selftest.json` for the expected exit statuses. The self-test
uses ordinary toolchain libraries; all startup, linker, transport and syscall source in
this repository is newly written. No startup example or library source is vendored.

## Firmware adapter

Link `runtime/startup.c`, `runtime/arguments.c` and `runtime/io.c` with your program,
using `-nostartfiles -T emu/runtime/mps2-an500.ld`, the selected CPU/ABI flags and the
ordinary C/C++ runtime libraries. Do not link rdimon/nosys syscall implementations too.
The M7 runtime enables CP10/CP11 when compiled with hardware floating point.

The layout uses 4 MiB of executable memory at zero and 4 MiB of data memory at
0x20000000. Data has a separate load address and is copied at reset; BSS is cleared
before constructors. The top 128 KiB is reserved for the descending stack; `_sbrk`
rejects growth beyond the heap bound. This is not an MPU or a stack-overflow detector.
The initial vector table reports faults and unexpected core exceptions, then exits 125.
This is a synchronous simulator runtime, not a peripheral/interrupt emulation layer.

The runtime implements the newlib file/stdio calls needed by the adapter. Unsupported
open flag combinations fail with ENOTSUP; `_kill` fails with ENOSYS. File offsets are
bounded to signed 32 bits. Files are byte-preserving, including C text mode. Arguments
come from `emu-argv.bin`: `G2A1`, little-endian argc, then a uint32 byte length and UTF-8
bytes per argument. Limits are 64 arguments and 8192 bytes including terminators;
NULs, truncated/trailing data and oversized inputs fail. No shell parsing is involved.

Provide a JSON build manifest (`version: 1`) with `machine`, `cpu`, `abi`, `variant`,
`profile`, `compiler`, `newlib`, `source`, `compile_flags`, `link_flags`, and `elf_sha256`.
CPU, arithmetic variant (`strict` or `board-flags`) and timing profile are separate.
Profile names are firmware-owned; this generic runner does not infer timing from CPU.
Record exact compiler/newlib identities, full flags and source revision/content state;
additional firmware provenance fields are preserved. See the self-test's `build.json`.
The runner rejects unsupported machine/variant/schema and a mismatched ELF hash.

The guest command line for a firmware run is:

```
simulator PROGRAM_BASENAME --out main.jsonl --meta meta.jsonl --max-seconds N [--setup SETUP_BASENAME]
```

Main and metadata files must both be produced on success. Firmware recording schema,
completion-record and profile/rate checks belong to the firmware adapter/check layer;
this generic runtime cannot infer them from an arbitrary ELF. Stage one does not yet
claim recording equivalence for a firmware corpus.

```sh
python3 emu/run.py run --elf firmware.elf --build-manifest build.json --program corpus/one.gcode --setup corpus/_setup.gcode --output runs/one
python3 emu/run.py corpus --elf firmware.elf --build-manifest build.json --corpus corpus --setup corpus/_setup.gcode --jobs 4 --timeout 120 --output runs/corpus
python3 emu/run.py replay runs/one --output runs/replayed
```

Corpus discovery includes `*.gcode` recursively, excluding basenames beginning `_`.
Each gets its own process/directory. Exit failures and timeouts fail the command and
remain visible in `summary.json`; they do not stop other runnable corpus members.
Python exceptions or interruption fail the command and may leave an incomplete summary.
`--max-seconds` is the guest's simulation limit; `--timeout` is host wall time.
QEMU timeout is reported separately with status `timeout` and code 124.

## Capture and trust boundary

Each capture contains a copied ELF/build manifest, separate saved inputs, working files,
stdout/stderr, exit status, wall time, QEMU identity, runner source hashes, full command,
and SHA-256 inventories. Inputs are snapshotted before execution, so guest mutation does
not alter replay inputs. Replay verifies their checksums and build/argv consistency and
writes a new capture. Original captures are never overwritten by these commands; they
are ordinary writable files, not filesystem-enforced immutable storage. A manifest left
at `running` means an interrupted/incomplete run, not success.

Run only trusted ELFs. QEMU semihosting can read/write host files as the invoking user;
a per-run working directory is isolation for reproducibility, **not a security sandbox**.
Do not provide a hardware device path or use this runner for untrusted binaries.

Specifications used: [QEMU MPS2 machines](https://www.qemu.org/docs/master/system/arm/mps2.html),
[QEMU MPS2 memory map](https://github.com/qemu/qemu/blob/master/hw/arm/mps2.c), and
[Arm semihosting ABI](https://github.com/ARM-software/abi-aa/blob/main/semihosting/semihosting.rst).
The firmware-owned strict comparison, board-flags reports, M3 support and scheduled/manual
workflow are subsequent integration stages. No pull-request workflow is added here.

### Cortex-M3 runtime

`mps2-an385` / `cortex-m3` is also supported, with software floating point and its
own SRAM linker layout. The startup's FPU enable is compiled only when the selected
CPU has an FPU. CPU/ABI selection does not choose a firmware timing profile.
Run the same initialization, arguments, file I/O, fault, exit and timeout tests with:

```sh
python3 emu/selftest.py --cpu cortex-m3 --cc "$HOME/opt/arm-gnu-toolchain-13.2.Rel1-x86_64-arm-none-eabi/bin/arm-none-eabi-gcc" --output NEW_M3_SELFTEST_DIR
```

The machine's executable SRAM at zero and data SRAM at 0x20000000 each provide
4 MiB, as in the AN500 layout. These are QEMU MPS2 layouts, not a physical board's
memory map. The firmware adapter must compile all its objects for the selected CPU
and supply the matching manifest and profile.
