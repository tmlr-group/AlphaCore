# Search and deep links in the workflow inspector

The workflow inspector searches the currently loaded saved execution. It covers
native event and call IDs, labels, agent identity, status and retained payloads.
A tool search includes its directly linked argument and return data. Event-kind
filters and ten-row result pages preserve distinct repeated calls; search does not
merge equal text. This is not a cross-run server index or a search of missing data.

Selecting a search result uses the same selected native node as the call tree,
workflow canvas, full evidence graph, timeline and detail drawer. A payload without
a compact-view representation remains selected and is explicitly marked as outside
that view. The drawer compares produced tool data with actual supplied observation
pages for saved Bio requests, without inventing a controller rule.

The URL retains the outer tab, view, search query, kind, task/sample/attempt/execution
identity, selected node, result-file SHA256 and drawer state. Use "Copy current view
link" to copy the browser URL. Refresh reopens the same saved selection. Browser
Back restores its prior selection and drawer state. A missing/ambiguous execution or
changed result digest produces a warning rather than selecting a nearby row/call.
Reordering attempt rows does not retarget a link. Result digest scope is one saved
JSONL file; it is not an assertion that original upstream files were reverified.

Query fields: tab=workflow; wf_task; wf_sample; wf_attempt; wf_execution; wf_node;
wf_digest; wf_view (tree, rounds, evidence, timeline); wf_q; wf_kind; wf_details.
Search text is present in copied URLs: review it before sharing a link.

Bio scientific outcomes are continuous, not binary accuracy. Canonical null
statistics remain Unknown in the list/detail/comparison interfaces; recorded zero
values remain zero. Retained unscored predictions are not assigned a scientific
score. Continuous metric means, when actually measured, come from Diana's canonical
benchmark_metrics rather than a second GUI computation.

Real acceptance uses two saved K562/P53 Bio executions. The server-side acceptance receipt records input digests and browser checks.
No raw evidence, screenshots or reports are bundled into this repository or copied
to the local client. See Diana docs/workflow-bio-inspection.md for provenance limits.
This increment remains partial work on #152; it does not implement live ingestion,
cross-run indexed/cohort search or all large-trace/media inspection requirements.
