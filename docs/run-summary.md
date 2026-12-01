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
produce `pack: null` with a bounded failure reason. For an added program, the new program
text can also be run on the base build; see [the base-probe proposal](added-before-proposal.md).
A successful probe supplies a measured before side and first difference, while the
status stays `added`. An unavailable probe preserves the after-only result.
Symmetry-only limit probes outside the corpus appear separately in `limit_only`,
with gate status and violation evidence; no corpus capture or failed program is invented.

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

## Static previews and the PR comment

`summary.py` now adds `image` when a pack is available. `preview.py` draws SVG from
numeric pulse intervals and block extents only: speed is `60 * hz / (steps_per_unit *
interval)` in mm/min or deg/min. Curves retain min/max samples per display column,
with a global sampling budget and a hard 60,000-byte limit. The same first-difference
window is used; when no difference tick exists, the first 200ms is shown. Missing
packs have no image. Program names must match the corpus path pattern; reply and PR
text are never drawn. The fixed white canvas, viewer light-theme orange before (--c0 #c2410c) and teal after (--c1 #0f766e) curves
remain legible on either page theme. Width is 960; lines are 0.8px; speed ticks use
nice steps and time ticks use round milliseconds. Multiple motors of one unit share that unit's
panel; this is an interval-speed preview, not a vector feed-rate reconstruction.

The publisher verifies SVG against an element/attribute allowlist before uploading
its deterministic gzip bytes with `Content-Type: image/svg+xml`. Images precede the
summary. The service supplies the embedding URL `/i/sha256/<hash>.svg` and its CSP.

```sh
GH_TOKEN=... GITHUB_REPOSITORY=owner/repo G2VIEW_PR_NUMBER=123 \
  python3 sim/tools/check/comment.py --summary sim/build/run-summary.json \
    --service https://viewer.example --run-id "$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
```

The token and repository are environment inputs; the PR number must also come from
a trusted event/API association. The summary must agree with them. The first line
is `<!-- g2emu-motion-summary -->`, then the facts table and up to twelve linked
pictures; remaining results are plain links. Only the marked github-actions[bot]
comment is updated; another author's copied marker is ignored. Pagination is bounded,
redirects refused. With no service or token it prints the body and succeeds without
writing. `--api` permits loopback for tests; normal use defaults to GitHub's API.

## Optional fork follow-up: review before enabling

`proposed-fork-preview.patch` applies **after** `proposed-sim-summary.patch`. It adds
only a data-artifact upload to fork runs and a base-repository `workflow_run` follow-up.
It is disabled unless the owner sets `G2VIEW_FORK_PREVIEWS_ENABLED=true`. It always
checks out pinned tools from g2emu, never the fork revision, and never sources or
executes artifact files. The trusted event chooses the source run and artifact. Fork workflow-run events have
`pull_requests: []`, so resolution uses GET /repos/{base}/pulls?state=open&head={owner}:{branch},
with owner and branch from head_repository.owner.login and head_branch. Exactly one
result must have matching head.sha, head.ref and head.repo.full_name. Zero, several,
or a moved head prints a skip message and leaves the ready output unset. Both writes
require ready=true. Concurrency groups use the event head repository plus branch. Every object is
hash-verified with file count/size limits, symlinks rejected, and SVG checked before
publication. The source run ID/attempt names the result, while the Worker stamps the
base publishing workflow's actual identity. The PR API response is read directly in the trusted verifier; the artifact cannot
provide it. Verification must succeed before publication or commenting.

Risks requiring the owner's and service author's review:

- **A fork chooses its own measurements.** Matching SHA-256 proves bytes, not firmware
  correctness. The Worker must classify this allowlisted follow-up as **preview**, even
  though its OIDC identity is on the default branch. Do not enable the workflow until
  that policy exists. Its `verified` identity attests the publisher, not the fork's code.
  The source run is linked by its ID; claims inside the summary remain untrusted.
- The privileged job has comment and OIDC permissions. Pinned trusted code and data-only
  parsing prevent executing a fork, but parser vulnerabilities and resource exhaustion
  remain attack surfaces. Byte/object limits and the ten-minute cap bound exposure;
  artifact download itself happens before unpacked-byte verification.
- Hash and SVG validation cannot prevent a fork drawing misleading numeric curves.
  The viewer/comment must identify preview provenance rather than imply a trusted test.
- Comment writers serialize creation/update (PR number for same-repository jobs;
  head repository and branch for fork jobs).
  The current-head check rejects stale fork commits, but re-runs of the same head can
  still finish out of order; GitHub does not promise queue ordering. An older measurement
  of the same head may therefore be the last comment. Manual writers outside this
  workflow do not participate in its concurrency group.
- Fork resolution is tested with a recorded-shape event whose pull_requests is empty;
  head repository, owner, branch and SHA are bound to the base API response. It has
  **not been run on GitHub**. Default-branch installation, source workflow identity
  and service audience require a hosted rehearsal by the owner.


### Fork artifact trust boundary

Before any publication, fork_report.py replaces repository with the base repository,
commit with event head_sha, base_commit with the API PR's base.sha, and **all** PR fields
with the API response (number/title/URL/author/body, with the normal text bounds). Unknown
summary fields, including artifact-supplied verified identity, are discarded. Totals are
recomputed. API title/body remain human text, but are not inserted into the comment.

Retained contributor measurements are: supported profile/rate; unique corpus-pattern
program names (200 chars maximum); enum status; before/after lock entries (exact fields,
64-hex hashes, bytes <=512MiB, records/segments <=10 million, safe-integer end ticks and
1–16 signed safe-integer motor counts); nullable first differing ordinal/tick; nullable
64-hex pack/image hashes; flat violation lists (<=1000, known fields only, finite numeric measurements,
corpus-pattern names, check/axis enums and restricted phase text); enum failure stage and bounded integer exit status.
Free-form failure reasons are length/type checked then replaced with a fixed
Contributor-reported stage failure message. No retained arbitrary string reaches Markdown:
names use the corpus pattern, status/stage are enums, table metrics are validated numbers,
and failure prose is fixed. SVG is independently allowlisted. These are validated claims,
not trusted measurements. Object hashes still prove only integrity.

The fork comment always contains the fixed line: “Measurements were produced by the
contributor’s run and were not re-run by the base repository.” The trusted workflow passes
--contributor-run; an artifact cannot opt out. The verifier rewrites run-summary.json with
this sanitized summary before publishing or commenting.

### Action pin verification

On 2026-12-01, each pin was checked with git ls-remote against its action's own GitHub
repository (not a mirror), resolving the named release tag:

- https://github.com/actions/checkout.git refs/tags/v7 → 3d3c42e5aac5ba805825da76410c181273ba90b1
- https://github.com/actions/upload-artifact.git refs/tags/v7 → cf430e030ddbb5b0abf93d22962f4752f3646cd9
- https://github.com/actions/download-artifact.git refs/tags/v4 → d3f86a106a0bac45b974a628896c90dbdf5c8093

Both patches use those full commit IDs. This verifies origin/tag correspondence, not a
source-code audit of the actions; repeat the origin checks before applying the patches.

## Limit-only results and service bounds

Synthetic symmetry paths come from `limits_time.CASES`, not one corpus file. Their
observations are now in an optional top-level `limit_only` list instead of fake
program rows. Corpus `totals` describe only `programs`; limit-only gate failures are
shown explicitly in the shared report/Markdown section. Full proposed service shape:
[report contract additions](report-contract-additions.md). The service must accept
this field before tools that emit it are deployed.

PR title, URL, author, body and all emitted failure reasons are bounded in UTF-16
code units, matching JavaScript validation. Supplementary characters are never split
in half. The source program names and numeric evidence are validated identifiers and
measurements, not text that may be silently shortened.

Before its first network write, `publish.py` checks the summary's 256 KiB request
limit and stages the exact gzip bytes for every referenced object/image. Objects may
be at most 8 MiB compressed; images at most 128 KiB compressed and 512 KiB expanded
(the SVG allowlist remains stricter at 60,000 expanded bytes). An oversized late
object cannot leave earlier objects uploaded. Staging uses temporary disk space up
to the total compressed upload size and is removed on success or failure. It prevents
input-store changes during upload from replacing the preflighted bytes.

This is local preflight, not a multi-object storage transaction. Network/storage/auth
failures or other server schema failures can still leave partial uploads; the run
summary is uploaded last. Worker-side verified-stamp overhead is also not known from
an arbitrary uploader credential, so keep generated summaries comfortably below the
request cap. The actual real comparison is well below it. The new fields in this
branch must be coordinated with the service's closed schema before publication.
