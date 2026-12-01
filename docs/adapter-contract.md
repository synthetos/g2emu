<!-- SPDX-License-Identifier: GPL-2.0-only -->
<!-- Copyright (c) 2026 Riley Porter -->

# Firmware adapter contract for check/

These tools are packaged independently of firmware revisions, but the current checker
implements the **g2core-family recording and motion model**, not an arbitrary controller
model. A firmware adapter promises the following semantics; another numerical or
kinematic model needs an explicitly supported schema, not renamed fields.

**Invocation and layout.** The simulator directory contains `Makefile`, `corpus/`,
`recordings/` and the firmware's known-limit/sanitizer lists. `make` builds
`build/g2core-sim`; `G2CORE_SIM` selects another executable. Set `G2EMU_SIM_ROOT` for
standalone tools. `corpus/**/*.gcode` contains programs; underscore-prefixed files
are excluded and `corpus/_setup.gcode` is the common setup. References mirror program
paths as deterministic `.jsonl.gz` files. The executable accepts
`PROGRAM --setup SETUP --out MAIN --meta META --max-seconds N`, executes setup before
program input, and exits nonzero on failure or machine-time exhaustion. The runner
also imposes a wall timeout. Exit zero requires a complete main recording; missing
metadata is an error when checking limits. Normal captures are main `.jsonl` and
adjacent `.meta.jsonl`; existing gzip main captures can also be checked.

**Main schema.** First record is `t:"header", harness:1, board, dda_hz`. Supported
timing profiles are `gquintic-g`/400000 and `due`/100000; the latter changes timing,
not the host's motor/pin topology. Rates are positive integer ticks/second and must
match the named profile. `k` is an integer DDA tick; `seg.k` is preparation time.
Segments contain `st` fractional steps per motor, `v0/v1` scalar velocities in path
units/minute, and `dt` in minutes. The other supported types are `dwell`, `oobdwell`,
`cmd`, `out`, `in`, `pm`, `en`, `me`, `md`, `tx` and the final `end`; `end.k`, `steps`,
`pos` and `hash` describe the final timeline. Unknown types/schema/profile combinations
fail rather than being interpreted as defaults. Additional fields may be informational.
Main references compare byte-for-byte; no header rewriting or tolerance is applied.

**Metadata version 1.** `meta_header` has `version:1` and the same `dda_hz` as main.
Settings snapshots have `version:1`, `before_record`, observation `k`, positive `jt`,
exactly six ordered XYZABC axis objects (`jerk_max`, `jerk_high`), and motor objects
(`axis`, `steps_per_unit`). XYZ units are mm; ABC units are degrees. Mapped motors
need positive steps/unit; out-of-range axis values mean unmapped, with zero travel.
Multiple motors on one axis must agree. `planner` and `lifecycle` join by zero-based
main-record ordinal, one of each per segment, in preparation order. Planner `unit`
has six components; `position_steps` has one absolute fractional value per motor;
`motion_profile` is integer 0 (normal) or 1 (high jerk). Lifecycle carries block
identity, planned `duration_ticks`, actual `load_k`/`end_k`, and completed/interrupted/
cancelled/never_loaded state. An unloaded segment has null `load_k`. Block identities
promise contiguous straight motion with stable direction; the checker verifies that
promise. Metadata versions other than 1 are currently unsupported, including version 2.

**Physical model.** Sum motor step deltas across a block, divide by steps/unit and
normalize in g2core's mixed six-axis path space. Absolute target positions and their
subtractions are IEEE binary32 rounded; endpoint half-ULPs plus subtraction half-ULPs
bound direction uncertainty. The junction bound per axis is
`(sqrt(3)/10) * (jt/1000)^2 * jerk * 1e6`, using the outgoing block's motion profile.
`jt` is thousandths of a minute; stored jerk is millions of axis units/minute cubed.
The separate velocity-endpoint allowance is 0.01 axis units/minute. Interrupted
segments use linear velocity interpolation over actual executed ticks. These are
family assumptions, not universal machine invariants.

**Protocol and symmetry.** Reply-error counting reads g2core JSON `f` footers; the
startup status-15 EEPROM announcement is special-cased. Symmetry generates G21/G90/
G94/G92/M2 and `{fro}` controls, with family default feeds/settings (the 40-unit/min
square assumes the default junction bound). It sums segment `dt * 60` in seconds;
allowance is **one capture tick** plus `1e-5 * max(forward, reverse)` seconds. Both
captures must use the same rate. Summary machine duration instead uses `end.k/dda_hz`.
Do not run this preset suite against unrelated settings and claim a generic verdict.
Sanitizer path recognition currently assumes `g2core/` and `host/` source roots;
new firmware roots require explicit support. Supporting another profile/schema requires
adding validated semantics and tests, never silently selecting the closest existing one.
