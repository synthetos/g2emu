<!-- SPDX-License-Identifier: GPL-2.0-only -->
<!-- Copyright (c) 2026 Riley Porter -->
# g2emu

Test tools for g2core-family motion controllers that do not depend on one firmware version:

- **`check/`** runs a firmware's test programs on its PC simulator and judges the result: recordings compared
  byte for byte, motion checked against the machine's own limits, sanitizer reports compared with a known set.
- **`bench/`** records step pulses from a real board with a logic analyser and compares them, pulse for pulse,
  with a simulation or with another capture.

**[`emu/`](emu/README.md)** runs an ARM build of a simulator on an emulated Cortex-M
processor (QEMU). It includes a generic M7 runtime, capture/replay runner and self-test;
firmware-specific ARM integration is a separate stage.

A firmware repository keeps what is specific to it: the build that compiles it for a PC, its test programs, its
expected recordings and its lists of known violations. It takes this repository as a submodule for the tools.

## Contents

- [Quick start in a firmware repository](#quick-start-in-a-firmware-repository)
- [The simulator directory](#the-simulator-directory)
- [check/ci.py: the whole recipe](#checkcipy-the-whole-recipe)
- [check/recordings.py: run, compare, regenerate](#checkrecordingspy-run-compare-regenerate)
- [check/limits.py: motion limits](#checklimitspy-motion-limits)
- [check/sanitizers.py: sanitizer reports](#checksanitizerspy-sanitizer-reports)
- [Changing motion on purpose](#changing-motion-on-purpose)
- [bench/: a real board](#bench-a-real-board)
- [Using the tools outside a submodule](#using-the-tools-outside-a-submodule)
- [Licence](#licence)

## Quick start in a firmware repository

g2core carries this repository at `sim/tools`. From the root of a g2core checkout:

```sh
git submodule update --init sim/tools
python3 sim/tools/check/ci.py --jobs 4
```

That builds the simulator, runs the unit tests, runs every program in `sim/corpus/`, compares each recording
with `sim/recordings.lock.json` (or legacy `sim/recordings/`), and checks the motion limits against `sim/limits-known.json`. It is the same command the
firmware's CI runs. It needs Python 3 (standard library only), GNU make and a C++ compiler that can build 32-bit
programs (`g++-multilib` on Ubuntu). Set `CXX` to choose the compiler.

The exit status is 0 only when every stage passed.

## The simulator directory

The tools work on one directory in the firmware repository, here called the simulator directory. They expect:

| Path | What it is |
|---|---|
| `Makefile` | builds the simulator executable into `build/` |
| `corpus/` | the test programs (`*.gcode`), in sub-folders; `corpus/_setup.gcode` is sent before each one |
| `recordings.lock.json` | reviewed exact-byte hashes and recorded summaries; legacy `recordings/` is also supported |
| `limits-known.json` | the motion-limit violations that exist today, one entry each |
| `sanitizers-known.json` | the sanitizer reports that exist today, for the reviewed compiler |
| `scripts/` | the firmware's own simulator tests |
| `build/` | build output and the results of a run (not committed) |

The tools find it from their own resolved location, independent of the working directory.
Exactly one ancestor must contain `corpus/` and either `recordings.lock.json` or legacy `recordings/`, and it must also have a `Makefile`.
If multiple ancestors qualify, select one explicitly with `G2EMU_SIM_ROOT`; incomplete roots fail
with an instruction. A symlink to a whole checkout resolves to its real directory. A tools-only
symlink to a standalone checkout requires `G2EMU_SIM_ROOT`.

## check/ci.py: the whole recipe

```
python3 check/ci.py [--jobs N] [--output DIR] [all | build | tests | run | compare | limits]
```

| Stage | What it does | Fails when |
|---|---|---|
| `build` | `make` in the simulator directory | the build fails |
| `tests` | the tools' unit tests, then the firmware's `scripts/` tests | any test fails |
| `run` | every program in `corpus/` through the simulator, `N` at a time | a program crashes, times out or does not finish |
| `compare` | every recording against its committed reference | any byte differs, or a program has no reference, or a reference has no program |
| `limits` | motion limits, compared with `limits-known.json` | a new violation, a changed one, or a listed one that no longer occurs |

`all` (the default) runs them in order and stops after `build` or `tests` if either fails. Results go to
`build/ci/` unless `--output` says otherwise; each stage writes `stage-<name>.json` with its status and time.
The environment variable `G2CORE_SIM` names a simulator executable to use instead of `build/g2core-sim`.

## check/recordings.py: run, compare, regenerate

```
python3 check/recordings.py run   [files ...] [--jobs N] [--binary PATH] [--no-build] [--output DIR]
python3 check/recordings.py check             [--jobs N] [--binary PATH] [--no-build] [--output DIR] [--recordings DIR]
python3 check/recordings.py regen [files ...] [--jobs N] [--binary PATH] [--no-build] [--output DIR]
```

- **`run`** runs the named programs, or all of them, and writes a recording and a metadata side file for each
  into `--output` (default `build/run/`). Use it to look at one program:

  ```sh
  python3 sim/tools/check/recordings.py run sim/corpus/feature/smoke.gcode --jobs 1
  ```

- **`check`** runs everything and compares with the committed references. With `--recordings DIR` it compares
  recordings that already exist and runs nothing. The first differing record of each program is printed.
- **`regen`** rewrites the committed references from a fresh run. Use it only when motion is meant to change;
  see [Changing motion on purpose](#changing-motion-on-purpose).

`--no-build` skips the build; `--binary` chooses the executable.

A recording is JSON lines: the firmware's replies, one record per stepper segment, events, and a final record
with each motor's step count, net position and a hash of its step timeline. The firmware repository documents
the exact fields.

## check/limits.py: motion limits

Judges recordings against the settings in force when they were made, not against earlier output.

```
python3 check/limits.py --recordings DIR --known limits-known.json [--report FILE] [--diagnostics FILE] [--survey]
python3 check/limits.py --corpus DIR --work-dir DIR --sim 'COMMAND' [--known FILE] [--report FILE] [--survey]
```

The first form checks recordings that exist, with their `.meta.jsonl` side files beside them or in
`--meta-dir`. The second runs the programs itself; `COMMAND` is the simulator command line with the
placeholders `{program}`, `{out}` and `{meta}`:

```sh
python3 sim/tools/check/limits.py --corpus sim/corpus --work-dir sim/build/limits \
    --sim 'sim/build/g2core-sim {program} --setup sim/corpus/_setup.gcode --out {out} --meta {meta}' \
    --known sim/limits-known.json
```

What is checked:

| Check | Rule |
|---|---|
| A | At a junction between two moves, no axis changes velocity by more than `(sqrt(3)/10) * T^2 * J` for that axis's jerk `J` and the junction integration time `T` |
| B | The same path takes the same time forwards and backwards |
| C | Abrupt starts and stops are reported; intentional stops are listed with their cause |
| D | The direction of the steps actually taken agrees with the planner's direction for the block |
| I | Indeterminate: a limit setting changed while motion was in progress; the entry must be listed in the known set |

Check B runs only when `--sim` is supplied, because it generates and executes mirrored paths.

Each violation is compared with `--known`. A violation that is not listed, a listed one whose numbers changed,
and a listed one that no longer occurs all fail, so the list always matches the firmware exactly. `--report`
writes every measured violation for review; it never changes the known list. `--survey` prints every program
with its worst violation and still returns the gate's status.

## check/sanitizers.py: sanitizer reports

```
python3 check/sanitizers.py --recordings DIR --known sanitizers-known.json --report FILE [--compiler-version V]
```

`DIR` holds the output of a run made with a simulator built with AddressSanitizer and
UndefinedBehaviorSanitizer. Reports are reduced to distinct sites (sanitizer, kind, source file, line) per
program and compared with the known set. Which reports a sanitizer can make depends on the compiler, so the known
set names the compiler it was reviewed with. Pass `--compiler-version "$($CXX -dumpfullversion)"`: with the same
major version a new or removed site fails; with another version the differences are printed and not judged. A
version that cannot be read is an error.

## Changing motion on purpose

A fix that changes how the machine moves carries its evidence in the same commit:

```sh
python3 sim/tools/check/recordings.py regen --jobs 4 --output sim/build/ci/recordings
# Use the same captures directory that the following limits stage reads.
git diff --stat sim/recordings                            # exactly which programs moved differently
python3 sim/tools/check/ci.py limits                      # lists entries that are now stale or new
```

From the firmware repository root, edit `sim/limits-known.json` by hand: remove the violations the fix clears, and explain any that changed. The
tools never edit that list themselves. Run `ci.py` again; it must pass.

If a unit test fails after the change, investigate it: the recipe stops there on purpose. Running the later
stages on their own is a way to see more, not a substitute for a passing run. A test that asserts the old,
faulty value is updated only as part of fixing that fault, and the commit says so.

A fix for something no program reaches yet adds a program first: a `.gcode` file in `corpus/`, its recording from
`regen`, and its name in the known list's program manifest.

## bench/: a real board

Status: input validation and failure handling have an offline test suite. Capture and flashing use injected hardware adapters in tests; the revised hardware paths still need a real-board check. No test opens a serial device, connects to an analyser or invokes OpenOCD. Run `python3 -m unittest discover -s bench`; the same suite runs in this repository’s bench workflow.

Records the step and direction pins of a controller with a Saleae Logic analyser while sending it G-code, and
turns the capture into the step-timeline form the simulator writes.

Needs Python 3.11 or later, the `logic2-automation` package, and Logic 2 running with its automation server
(`Logic --automation`). `matplotlib` is needed only for plots.

### capture.py

```
python3 bench/capture.py OUT_DIR SECONDS 'SETUP;LINES' 'PROGRAM;LINES'
        [--serial PATH] [--saleae-port N] [--device ID] [--rate HZ] [--threshold V] [--channels N]
```

Starts a capture successfully before opening the serial port or sending any command, then sends setup lines one at a time. One second after setup finishes, it sends the program lines. `SECONDS` includes setup, that pause, program sending, and final position/status/build queries; too short a duration is rejected before hardware access. A conservative monotonic deadline prevents later sends after the capture budget expires.
A `|` inside a program entry joins lines into one write so they reach the planner together. `OUT_DIR` is created
and must not exist: a run is never overwritten. It receives `digital.csv` (every edge), `capture.sal`, and
`run.json` (the lines sent and received chunks with host timestamps, raw replies to position/status/build queries, capture settings, and completion or failure status). Replies are not parsed into verified position/build fields. Sender errors propagate synchronously; there is no background sender left running after failure. A failed run retains its manifest and any capture artifacts already exported.

The serial port defaults to `$G2EMU_SERIAL`, else the only `/dev/serial/by-id/*TinyG*` port; the analyser
defaults to `$G2EMU_SALEAE_DEVICE`, else the only physical device.

### sal2steps.py

```
python3 bench/sal2steps.py CAPTURE_DIR [--map X=10:8,Y=9:7,Z=11:6] [--out FILE] [--hz N]
```

Writes `board.steps`: one line per step pulse, `tick motor dir`, at 400 kHz ticks, with tick 0 at the start of
the capture. This quantizes analyser timestamps to the selected clock (400 kHz by default); it does not preserve full analyser resolution. `--hz` selects a different clock, and collapsed same-motor pulse ticks are rejected. `--map` gives each motor's step channel and direction channel. Direction low counts as positive.
`board.steps.json` beside it records the source file's streamed checksum, the map, pulse counts and net position. Both outputs use exclusive creation: existing files, symlinks and source aliases are rejected. Failed conversion removes its partial outputs. CSV readers resolve `Channel N` headers, so reordered or subset exports work when every requested channel is present. Malformed rows, non-binary levels, non-finite or non-increasing timestamps, and missing channels fail loudly.

### compare_steps.py

```
python3 bench/compare_steps.py A.steps B.steps [--hz-a N] [--hz-b N] [--label-a A] [--label-b B]
        [--steps-per-mm N] [--plot OUT.png]
```

Aligns the two timelines on their first pulse and prints, per motor: pulse counts, net position, how many
pulses differ in direction, the largest pulse-time difference, a fitted clock ratio between the two sides, and
what remains after that fit. Exit status 0 when counts, directions and net positions agree; timing differences
are reported, not judged. A timeline's tick unit is the step clock of whatever produced it: 400 kHz for the default simulator,
100 kHz for a simulator built with Arduino Due timing. The rate is read from the recording header or the sidecar beside
the file; give `--hz-a` or `--hz-b` only for a file that has neither, and a rate that conflicts with the file's own is an error. Rates and scales must be finite and positive. Malformed rows, invalid directions, negative/decreasing ticks and duplicate ticks on one motor are errors (exit 2). Two empty timelines agree; an empty and a nonempty timeline do not. Plot output is created exclusively.

### Smaller tools

```
python3 bench/count.py    CAPTURE_DIR STEP_CHANNEL DIR_CHANNEL        # forward, reverse and net pulses
python3 bench/segments.py CAPTURE_DIR [STEPS_PER_MM] [X=10:8,Y=9:7] [--gap SECONDS] # runs of pulses with entry, exit and peak speed
python3 bench/rate.py     CAPTURE_DIR STEP_CHANNEL [STEPS_PER_MM] [--out FILE] # speed around the largest change
bench/flash_due.sh IMAGE.bin [--probe JLINK_SERIAL] [--serial PATH]     # Arduino Due through a J-Link with OpenOCD
```

Pulse runs are grouped independently per motor and direction, then displayed in time order. By default a pause does not split a same-direction run; `--gap` makes that policy explicit. A single pulse has no speed estimate. `rate.py` reports insufficient data for short captures and writes `feed_profile.json` (or `--out`) exclusively. The shared steps/mm argument applies to every displayed axis; use separate invocations for axes with different scales.

The default channel map is the Due/gShield bench wiring X=10:8, Y=9:7, Z=11:6, not a universal pinout. Serial defaults to 115200 baud; analyser defaults are server port 10430, 16 digital channels, 12.5 MHz and 3.3 V. Select values appropriate to the connected equipment. Direction-low-positive is the explicit interpretation throughout these tools.

`flash_due.sh` delegates to `flash_due.py`. It is **Arduino Due only**: it writes and verifies flash at 0x00080000, sets the Due boot-from-flash GPNVM bit, resets, then waits for USB. It is not a general board flasher. OpenOCD failure or timeout returns nonzero even if a serial port already exists. Use `--probe` to select a J-Link when more than one may be connected; `--serial` selects the expected controller port. Without it, exactly one matching TinyG USB port must appear. Image paths are quoted as Tcl arguments. Tests inject the subprocess runner and USB lookup; they do not execute these commands.

### Example: board against simulation

```sh
python3 bench/capture.py runs/feed-300-600 9 '{"xam":1};{"1pm":2};G21 G90 G94;G92 X0' 'G1 X20 F300|G1 X40 F600'
python3 bench/sal2steps.py runs/feed-300-600 --map X=10:8
python3 bench/compare_steps.py simulated.steps runs/feed-300-600/board.steps --label-a simulator --label-b board --plot compare.png
```

## Using the tools outside a submodule

Point `G2EMU_SIM_ROOT` at a firmware's simulator directory:

```sh
G2EMU_SIM_ROOT=~/src/g2/sim python3 check/ci.py --jobs 4
```

The tools' own unit tests need the same variable:

```sh
cd check && G2EMU_SIM_ROOT=~/src/g2/sim python3 -m unittest discover -s .
```

## Licence

GNU General Public License, version 2. See `LICENSE`.

## Adapter compatibility and tick rates

See [the firmware adapter contract](docs/adapter-contract.md) for the CLI, corpus,
recording schema and g2core-family physical assumptions enforced by `check/`.
Machine-duration summaries and symmetry tick allowances use the recording header.

`bench/compare_steps.py` reads `dda_hz` from the matching `.jsonl` or `.jsonl.gz`
header and `tick_hz` from `<steps-path>.json` (as written by `sal2steps.py`).
Missing rates require explicit `--hz-a`/`--hz-b`; there is no 400 kHz fallback.
Conflicting metadata or explicit rates fail. Clock fitting and plotting are unchanged.

## Content-addressed recording locks

Converted firmware repositories commit `recordings.lock.json` instead of compressed captures.
`check` hashes every generated byte and compares all summary fields derived from that same recording:
record and segment counts, end tick and signed final motor positions (`end.pos`, not pulse totals).
Program membership and timing profile must match too. No network or credentials are used.
`regen` rewrites an existing lock; `regen --lock` opts a legacy repository into locks.
Lock regeneration requires the complete corpus. Legacy repositories remain supported until converted.

`regen --store DIRECTORY` additionally exports raw-byte-addressed deterministic gzip objects into
`DIRECTORY/sha256/<hash>`. `check --store DIRECTORY` uses verified local objects to show the first
differing record on failure. Without it, diagnostics look in `$XDG_CACHE_HOME/g2emu/objects`
(default `~/.cache/g2emu/objects`). Missing or corrupt reference objects never change a failure into
success. With no reference, regenerate the base revision in a separate checkout and compare its capture.
These commands do not contact a remote store. Local writes are atomic, idempotent and never overwrite
existing objects; both size and SHA-256 are verified on reads. Objects have a 512 MiB decoded limit.

`store.LocalStore.put_manifest` stores canonical UTF-8 JSON (sorted keys, compact separators, LF),
using the same uncompressed-byte identity. No publish workflow or remote backend is enabled yet.

Motion result publishing and the versioned pulse-detail layout are described in
[run summaries and view packs](docs/run-summary.md).
