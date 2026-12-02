# Upload concurrency and credentials

`check/publish.py --audience g2view --workers 8` uses the Actions-provided
`ACTIONS_ID_TOKEN_REQUEST_URL` and `ACTIONS_ID_TOKEN_REQUEST_TOKEN` to obtain
short-lived identity tokens. It requests the first token only after local
preflight, refreshes at 180 seconds before further requests, and refreshes
once on a 401. Concurrent requests share the refresh. Tokens are never printed.
The request capability must remain valid for the job; loss of it fails publication.

Without `--audience`, `--token-env` (default `G2VIEW_ID_TOKEN`) retains its static
credential behavior for local tests and other callers. A static token cannot be
refreshed. `--workers` defaults to 8 and accepts 1–32. The issue publisher exposes
the same worker count and always requests the g2view audience.

Local validation and all presence checks finish before object writes. Presence batches (up to 128 hashes each) run in parallel. Each phase keeps at most
`workers` requests in flight, replacing finished requests immediately. Once a
failure is observed, scheduling stops and outstanding requests drain before the
error is reported; no later phase or summary is published. Results are returned
in input order; if several requests fail, the earliest input error is reported. Every object dependency
is stored before the summary, which is written last and alone. All dependencies (slices, overviews, separately stored lanes and pictures)
finish in the first phase; root indexes and paired packs follow in a second
parallel phase. Thus newly published roots never precede their pieces.

Each object PUT can retry once on 503 (renewal racing expiry). Authentication
recovery on 401 is separately bounded to one refresh/retry per request, including
presence checks and the final summary. A repeated refusal fails the run. A
successful 200 renewal counts as storage. No other HTTP error is retried.

## Job-log diagnostics

Every publication emits `publish-stats` JSON lines to stderr at phase boundaries,
after completions when at least 15 seconds have elapsed, and on success or exception.
Phases are preflight, presence, dependencies, roots, summary, plus identity
requests. Outcomes are stored, existing, renewed; refused counts every non-2xx
attempt, including recovered 401/503 responses, while retried counts retries
actually selected. Requests include identity GETs. `bytes_sent` counts application
body bytes offered per attempt, including retries (not headers/TLS or packet-level
acknowledged bytes). Presence hits are counted separately from PUT existing
responses. Response status counts and median/p95/worst request durations are
reported per phase; duration includes opening the connection through reading and
closing the response. Identity wall time overlaps its calling phase, so phase
wall times should not be summed with identity time.

No URLs, hashes, program labels, credentials or response bodies enter statistics.
Normal errors produce a final failed report. Abrupt process termination/SIGKILL
cannot promise a final line; phase-start and periodic progress lines preserve the
last completed observations. Reporting doesn't change publication ordering or
make a failed object upload eligible for summary publication.

A final plain-language line counts objects already held (presence hits plus
existing-object PUT responses), renewed, and newly stored, with total wall time.
These object counts exclude the summary and count successful outcomes only; a
failed publication is labelled as failed.
