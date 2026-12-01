# Motion report Markdown

The comment, published job summary, and local summary share the renderer in
`check/run_display.py`. The first line gives corpus changes/failures, generated-move
check failures, and (when a service address is available) the run link. A run with
no changed or failed programs and no changed or failed generated checks has no
table. Local output has no service link because it has no published run address.

Program columns are selected from the displayed rows: measurements require a
before/after capture; final-step equality requires a pair; first difference,
violation deltas, failure and before-source columns appear only when relevant.
Generated checks show counts; only failed checks or checks with added/removed
violations have rows. Full evidence remains in the summary JSON. Comments and the
workflow job summary retain up to 12 pictures, then plain program links. Input
order and escaping are preserved; PR title, author and body are not rendered.

## Tested commit and PR head

`summary.py --commit` records the supplied tested revision. The g2 workflow
passes `github.sha` and uses the default checkout. On `pull_request`, this is the
synthetic merge revision (`refs/pull/<number>/merge`), not the contributor's head.
On a branch push it is the pushed commit. For run 46713261079-1 both the summary
and the Worker's verified stamp identify
`9130b6c250ad1570e7a38ae0a6032d2144b96753`: that is the revision actually tested.
Replacing it with the PR head would misidentify the measured build.

Showing a separately labelled PR head alongside the tested merge SHA would help
readers correlate a report with their commits. It should be taken from that run's
`pull_request.head.sha` event field (validated as a full SHA), never from the PR's
current head queried later, and labelled as context rather than tested identity.
The existing closed summary contract does not carry that field. This change does
not add it or alter the Worker stamp. Keep the no-change comment's requested
one-line form; a future provenance detail on the run page can show both identities.
