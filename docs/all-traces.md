# Single-run traces and content reuse

Every summary row has `trace`: a content hash of a single-run level-of-detail
index, or null when no usable current capture exists (including removed
programs). Existing paired `pack` and `image` are separate and unchanged.
Trace conversion failure records a bounded compare-stage failure unless the row
already has a more specific failure. A successful capture can retain its trace
even when a limit check failed.

The gate retains all step timelines. `summary.py --jobs 6` converts independent
programs in processes, preserving deterministic program ordering and object
bytes. Complete gate captures are reused; missing sidecars require a verified
recapture with the explicit binary/corpus/setup. Metadata is part of trace
identity: a main-recording hash alone is not sufficient to reuse a trace.

Publication preflights and stages the complete union of trace, pair and image
objects before any network writes. It POSTs sorted unique hashes to
`/objects/present` in batches of at most 128, using the same identity and client
name as PUT. Responses must be bounded JSON with only `present`, a unique subset
of the requested batch. Every batch must succeed before any PUT. Missing objects
are uploaded dependencies-first, then the summary. A service lacking the endpoint
fails closed; there is no silent fallback to uploading thousands of objects.

Service deployment must first accept the optional per-program `trace` hash/null
and implement presence with storage-area and retention rules. Presence says an
object is reusable, not merely that its hash existed at some point. Preview
objects written 23 hours ago with a 30-day lifecycle expire 23 hours before a new
30-day summary: a less-than-24-hour presence threshold alone does **not** make
them expire together. Keep objects at least 31 days for 30-day summaries, shorten
summary retention to 29 days, or explicitly accept/document that final-day gap.
Refreshing objects older than one day still requires rewriting their content;
conditional create-only PUT does not renew retention.

The new run page must choose `trace` for a single recording and `pack` for paired
comparison, with a clear unavailable state for null. Comment output still
summarizes changes; unchanged-run exploration starts at its run link.
