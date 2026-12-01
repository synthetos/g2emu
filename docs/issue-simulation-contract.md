# Issue simulation contract (BRIEF-20)

All mappings below are closed: reject unknown fields. Hash means 64 lowercase
hex characters; commit means 40 lowercase hex. Existing schema-1 validation,
object and summary budgets remain. See `check/simulation_contract.py` for the
publication-side validator and the handback samples for real emitted objects.

## Summary additions

- Optional per-program `trace`: hash or null. Existing corpus rows and paired
  `pack`/`image` semantics remain. Single-run indices are always level-of-detail.
- Optional top-level `coverage`: exactly `motion_sources_changed` (boolean),
  `recordings_changed` and `programs_added` (nonnegative safe integers). Present
  on corpus summaries made with `summary.py --source-root`; derived from git
  paths, corpus membership, and measured capture hashes. No requester prose.
- Optional top-level `simulation`: exactly `issue_number` (positive safe integer),
  `source_comment_id` (positive safe integer or null), `request_sha256`,
  `gcode_sha256`, `setup_sha256` (hashes), `control_sha256` (hash or null),
  `tools_commit` (commit), `overlay` and `overlay_image` (hashes or null).
  `overlay_image` is one small addition to the design: it supplies the requested
  control/reproducer preview without replacing either single-program picture.
  Both overlay fields are null together, or non-null together when both valid
  traces exist. An overlay can include a capture with observed limit violations.

A simulation summary has exactly `schema`, `repository`, `commit`, `base_commit`,
`profile`, `programs`, `totals`, `simulation` before Worker stamping. No
`pull_request`, `base_probe`, `limit_only` or `coverage` is emitted on simulation
runs. `commit` and `base_commit` both identify the approved default-branch build.
The Worker continues to stamp identity from OIDC. Do not label this as a firmware
before/after comparison. Profile is the actual capture's `name`/`dda_hz`.

Programs, in order: `submitted/reproducer`, then optional `submitted/control` iff
`control_sha256` is non-null. Each has exactly `program`, `status`, `before`,
`after`, `first_difference`, `pack`, `image`, `trace`, `violations_added`,
`violations_removed`; failed rows additionally have existing `failure`.
`status` is `measured` (only permitted in simulation summaries) or `failed`.
`before`, `pack`, `first_difference` are null. `after` is existing lock-entry
shape or null. `image`/`trace` are hashes or null; measured rows require all three.
`violations_added` contains the **observed** flat primitive violation records;
`violations_removed` is empty. A limits failure retains a usable trace/image.
Failure stage is `run`, `limits`, or `compare`; reason ≤500 UTF-16 units and
integer exit_status (the tool emits 1). Missing/rejected/timed-out captures fail
without inventing a measurement.

Totals retain their existing keys. `programs` is 1 or 2, `changed` is 0,
`failed` counts failed rows, `violations_added` sums observed records, and
`violations_removed` is 0. Simulation UI labels should say “submitted programs”
and “observed violations”, not corpus changes or newly introduced regressions.
A clean scan does not establish that the reported issue is absent.

Viewer links: existing `#run=<repo>/<id>&program=submitted%2Freproducer` (or
control) chooses `trace`. `#run=<repo>/<id>&overlay=1` should choose
`simulation.overlay`, labelled **control / reproducer**. Images use existing
`/i/sha256/<hash>.svg`. Comment output includes each program image and the overlay
image, with observed violation details (first 50 per program, explicit link to
all). No issue title/body/settings are reflected in the output.

## Frozen request artifact

`manifest.json` is canonical JSON (sorted compact keys, UTF-8, final newline).
Exact keys: `schema:1`, `repository`, `issue_number`, `source_comment_id`,
`requester_id`, `run_id`, `run_attempt`, `commit`, `tools_commit`, `setup_sha256`,
`gcode_sha256`, `control_sha256`. IDs are positive integers; nullable comment and
control identities follow the summary rules. `request.sha256` is the SHA-256 of
those exact manifest bytes plus a newline. G-code files are `reproducer.gcode`
and optional `control.gcode`, CRLF normalized once on intake; subsequent byte
changes, including CRLF substitution, are refused. No other artifact files or
symlinks are allowed. Input bounds: 32 KiB, ≤2,000 split lines, ≤256 ASCII bytes
per line, printable ASCII/TAB/LF only. Request snapshot SHA binds code, setup,
tools, default-branch revision, requester, issue/comment and run/attempt.

`simulate.py --snapshot DIR --binary FILE --setup FILE --profile-file LOCK
--output DIR` takes those frozen G-code files. It does not fetch a live issue.
The GitHub workflow runs it in a networkless, read-only runtime with only output
writable, no tokens, dropped capabilities, resource limits and host timeout.
Subprocess limits also apply in local use, but local CLI invocation alone is not
a network sandbox. Production gate configuration must precede enabling the
workflow with repository variable `MOTION_SIMULATION_ENABLED=true`.
