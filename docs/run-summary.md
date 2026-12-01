<!-- SPDX-License-Identifier: GPL-2.0-only | Copyright (c) 2026 Riley Porter -->
# Motion summaries and view packs

`check/summary.py` compares fresh captures against the current lock (the gate expectation)
and the base revision's lock (what changed). Both entries are derived from and validated
against recording bytes. `--known` is the current reviewed limits list; optional
`--base-known` supplies the earlier list for displaying accepted additions/removals.
Limit evidence uses the gate's identity and serialization tolerance, without human annotations.
Missing/invalid limits reports and failed/missing captures remain failures. This reporting
command never replaces the independent recording and limits gates.

All JSON is canonical UTF-8 with a trailing newline. Identity covers these uncompressed
bytes; local objects and uploads use deterministic gzip. No timestamp, timing measurement,
random identifier, local path or generated prose is inserted in a successful summary.
The event file is read as data: PR description is truncated to 4000 characters. Nothing
in a capture, PR or artifact is interpreted as shell commands, HTML or executable code.

## Capture and conversion

Run from a firmware checkout with its pinned tools:

```sh
python3 sim/tools/check/recordings.py run --no-build --jobs 4 \
  --keep-steps tinyg2/test_004_arcs__test_arcs --output sim/build/ci/recordings
python3 sim/tools/check/viewpack.py \
  --run after=sim/build/ci/recordings/tinyg2/test_004_arcs__test_arcs \
  --out sim/build/viewpack.json
# Add --lod --store sim/build/view-objects to write an index and its dependencies.
```

`--keep-steps` is repeatable, uses corpus-relative names without `.gcode`, and rejects
unknown names. `*` opts in for every program. Default runs keep no step timelines.
Use a fresh output directory; unrelated pre-existing files are not removed.

Every selected timeline must match the main end record's motor pulse counts, signed
positions and FNV hashes. The converter uses recorded rates and motor settings, including
scale/axis changes; linear units are mm, rotary units deg. Unknown scales fail conversion.
Blocks use explicit recorded G-code linkage when present. Current simulator metadata
records opaque block IDs only, so source-line labels require a future simulator hook;
no source line is inferred from a block ordinal. Digital/value changes, replies and
command events remain available. Labels are plain text.

For a changed program, `summary.py` first tries verified cached base bytes for the first
difference. A main recording alone cannot recreate individual pulses. Supply a separately
built base binary, base corpus and setup to recapture **only changed programs**, including
metadata and steps. Fresh after captures without steps are likewise recaptured separately
and checked against their actual gate hash and summary before use. Neither recapture can
silently replace a mismatching gate result. Missing base inputs, crashes or unknown scales
produce `pack: null` with a bounded failure reason. Added programs have no first difference.
Symmetry-only limit probes outside the corpus currently have facts but no pack; their
forward/reverse capture mapping needs an explicit simulator-side contract.

```sh
python3 sim/tools/check/summary.py \
  --base-lock ../base/sim/recordings.lock.json --lock sim/recordings.lock.json \
  --captures sim/build/ci/recordings --report sim/build/ci/limits-report.json \
  --known sim/limits-known.json --base-known ../base/sim/limits-known.json \
  --base-binary ../base/sim/build-view/g2core-sim \
  --base-corpus ../base/sim/corpus --base-setup ../base/sim/corpus/_setup.gcode \
  --binary sim/build/g2core-sim --corpus sim/corpus --setup sim/corpus/_setup.gcode \
  --base-captures sim/build/view-base --pack-captures sim/build/view-after \
  --store sim/build/view-objects --out sim/build/run-summary.json --lod \
  --repository owner/repo --commit "$HEAD_SHA" --base-commit "$BASE_SHA" \
  --event "$GITHUB_EVENT_PATH"
```

Paths to binaries should be absolute (a relative path is resolved by the simulator caller's
working directory). The proposed workflow supplies absolute paths. Comparison requires a
base with a hash lock; bootstrap against the first converted revision when the parent
predates that format. Profiles must match; comparing different tick profiles is rejected.

## LOD version 1

A root object has `kind: viewpack-index`, `schema: 1`, `meta`, `hz`, `slice_ticks`, `lanes`,
`overview` and `detail`. The single-file array format remains valid. Tick zero is the
recorded simulator origin, with no trimming or resampling. Run indices refer to `meta.runs`.
Lane identifiers enumerate the lanes of the equivalent single-file pack; a scale epoch
is a separate pulse lane with its own explicit `steps_per_unit` and `unit`.

Detail descriptors carry lane, run, start, end, sha256 and uncompressed bytes. Two-second
half-open slices include only their own pulses. A `pulse-detail` object has `first_ordinal`
within that lane, and `predecessor: [tick,direction]` (or null) for boundary intervals.
`d[0]` is relative to slice start, other deltas are between pulses. Direction starts forward
(0); `flips` toggles it before the indexed pulse, including index zero when initially reverse.
Ticks/deltas/ordinals are exact JSON integers within JavaScript's safe range.

Each `pulse-overview` has `bucket_ticks`, `lane`, `columns`, and sparse rows with columns
`start,min_interval,max_interval,count,forward,reverse`. The first pulse has no preceding
interval; an otherwise empty interval range is null, never zero. Intervals at a boundary
use the preceding pulse. Base buckets are 100ms, then factors of ten until there are at
most 1000 possible buckets. Missing buckets contain no pulses. Overview descriptors contain
lane, bucket_ticks, sha256 and bytes. A viewer can fetch only the desired level and slice.

Non-pulse lanes up to 32KiB are inline; larger lanes use an `object` hash and `bytes` in the
lane descriptor. These are whole-lane objects, not time-sliced yet. The viewer must fetch
these separately; overview-first opening does not require them. `object_keys()` enumerates
all root dependencies for upload. Raw simulator artifacts are not uploaded by this tool.

## Publish

```sh
python3 sim/tools/check/publish.py --summary sim/build/run-summary.json \
  --store sim/build/view-objects --service https://viewer.example \
  --token-env G2VIEW_ID_TOKEN --run-id "$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
```

Use the OIDC token only in the environment, never a command argument or artifact. HTTPS is
mandatory except loopback tests; redirects are refused. All local objects are hash/size
verified before writes; dependencies precede roots, and all packs precede the run summary.
A rerun needs its attempt suffix because run IDs are write-once. Missing address/token
skips successfully. Upload failure is visible but must be `continue-on-error` in CI.
Successful publication prints links and appends a Markdown table to GITHUB_STEP_SUMMARY.
Summary generation itself appends a local facts table, including for forks without uploads.
The service stamps verified identity; a producer never supplies `verified`.

The proposed workflow patch is a review artifact, not an applied workflow. It keeps OIDC
permission solely in a separate publisher job, checks out pinned trusted tools there,
and treats the regression artifact as data. Forks get the local job summary only. The
service address and audience are repository variables configured by the owner later.
No production service was contacted during development.

Paired packs with a known first-difference tick include the bookmark
`["First difference", from_tick, to_tick]` in meta. It spans 100ms on either side,
clamped to `[0, max(before end, after end)]`; published per-program time links use
exactly that window in seconds. Unknown ticks produce neither a bookmark nor a time
parameter. Local and published Markdown tables show segment counts and end times
before/after (seconds to three decimals), final-step equality, and added/removed
violation counts. Missing sides are shown as an em dash, not an inferred zero.
