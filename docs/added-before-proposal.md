<!-- SPDX-License-Identifier: GPL-2.0-only | Copyright (c) 2026 Riley Porter -->
# Before measurements for new corpus programs

A new regression program has no entry in the base lock. `summary.py` now attempts a
before measurement for a row whose status is `added`, using:

- the explicitly supplied `--base-binary` and `--base-setup`;
- the **current/PR** `--corpus/<program>.gcode`, not `--base-corpus`;
- a fresh directory under `--base-captures`, with main recording, metadata and steps
  retained. A previous run's files are never reused for this probe.

No new CLI flags are needed. Base inputs already supplied to the workflow remain
sufficient. `--corpus` must be supplied even when the after capture already has steps.

After a successful base run, the tool validates the recording/profile and verifies
steps against recorded pulse counts, positions and hashes. It scans that base
recording with the ordinary recording-based limits checker and compares its measured
violations with the current program's observations in `--report`. It does not invent a
base lock entry or treat the current known-failures list as base evidence. The independent
gate still compares the current side against its own lock and reviewed known failures.

The report keeps `status: "added"`. `before` is the normal lock-entry shape **computed
from the newly captured bytes**. The paired pack, SVG, first difference and display
window use those bytes. `totals.changed` counts the corpus addition even if the two
measurements are identical; violation totals are recomputed from per-program deltas.
A matching violation on both sides is neither added nor removed. This scan covers
recording-based invariants, not unrelated synthetic forward/reverse symmetry probes.

## Proposed optional program field: `base_probe`

This requires a coordinated update to the service's closed schema before publication.
The following is a proposal, not a claim that the deployed service already accepts it.

Successful probe (exact keys):

```json
"base_probe": {
  "status": "measured",
  "program_sha256": "<64 lowercase hex characters>"
}
```

This means `before` was measured now on the base build using the PR's program text;
it was **not** read from the base lock. `program_sha256` hashes the exact source file
bytes, checked again after the probe. The top-level `base_commit` identifies the
intended base build, just as for existing changed-program recaptures. The tool does
not cryptographically attest that the supplied executable was built from that commit.
No timing or temporary path enters a successful summary.

Unavailable probe (exact keys):

```json
"base_probe": {
  "status": "unavailable",
  "reason": "base firmware rejected a command: status 100 at tick 19"
}
```

`reason` is a single machine-derived line, at most 500 UTF-16 code units, with input
paths scrubbed. Missing inputs, nonzero/signal exits, wall-time timeout, incompatible
profile, invalid steps/metadata, or failed limits scanning all preserve the previous
**after-only** result: `before: null`, `first_difference: null`, and the original
added-row status/evidence. The base failure is not converted into a failed after gate.
If after-side pack generation itself fails, the existing failed-report behavior applies.
No measured before facts or partially computed limit delta are adopted on probe failure.

The simulator can reject a command but exit zero. JSON footer errors and text-mode
`g2core[mm|inch] err[n]` replies are treated as unavailable probes. The standard
`STAT_INITIALIZING`/“Loading configs from EEPROM” startup banner is excluded. This
conservative policy also declines before comparisons for intentionally error-producing
programs. A firmware that suppresses its errors cannot be proven to have accepted every
command just from a successful process exit.

For validation, allow `base_probe` only on added rows (or failed rows if subsequent
pack construction failed). For `measured`, require a non-null before entry and valid
source hash; for `unavailable`, require a null before entry and bounded reason. Reject
unknown keys and other status values. Absence means the existing base-lock behavior.

The shared Markdown renderer adds a **Before source** column when any row has a probe:
“base build, new PR program”, “unavailable: <reason>”, or “base lock”. Thus comments and
job summaries label the measurements immediately. The viewer should render the same
provenance when its schema support is added; merely displaying the numeric before
facts without that label is insufficient. Fork artifact sanitization does not yet
preserve this new field; do not enable it there without a matching provenance policy.

## Cost and bounds

One fresh base simulation, step validation/conversion and limits scan per added program,
plus the larger paired pack/image conversion. It inherits the existing 1,800-second
machine-time and 600-second wall-time capture bounds. Probes are sequential and their
capture sidecars remain for inspection; output cleanup belongs to the caller's workspace
retention policy. Existing rows and failed new gate rows do not gain this extra run.

The tested override example added about two seconds on the audit machine with both
binaries already built and after steps available. This is not a worst-case estimate;
large or hanging new programs can consume their full capture budget. Preserve an
appropriate workflow/job timeout when adding many new corpus programs.
