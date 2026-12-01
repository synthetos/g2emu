# Upload concurrency and credentials

`check/publish.py --audience g2view --workers 8` uses the Actions-provided
`ACTIONS_ID_TOKEN_REQUEST_URL` and `ACTIONS_ID_TOKEN_REQUEST_TOKEN` to obtain
short-lived identity tokens. It requests the first token only after local
preflight, refreshes at 180 seconds before further requests/batches, and refreshes
once on a 401. Concurrent requests share the refresh. Tokens are never printed.
The request capability must remain valid for the job; loss of it fails publication.

Without `--audience`, `--token-env` (default `G2VIEW_ID_TOKEN`) retains its static
credential behavior for local tests and other callers. A static token cannot be
refreshed. `--workers` defaults to 8 and accepts 1–32. The issue publisher exposes
the same worker count and always requests the g2view audience.

Local validation and all presence checks finish before object writes. At most
one batch of `workers` object writes is in flight. Objects in that batch may
finish after another object fails, but no later batch or summary is published.
Results/errors are consumed in deterministic input order. Every object dependency
is stored before the summary, which is written last and alone. All dependencies (slices, overviews, separately stored lanes and pictures)
finish in the first phase; root indexes and paired packs follow in a second
parallel phase. Thus newly published roots never precede their pieces.

Each object PUT can retry once on 503 (renewal racing expiry). Authentication
recovery on 401 is separately bounded to one refresh/retry per request, including
presence checks and the final summary. A repeated refusal fails the run. A
successful 200 renewal counts as storage. No other HTTP error is retried.
