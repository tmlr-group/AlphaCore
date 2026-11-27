# Saved workflow inspector

Open a saved run, select **Workflow efficiency & information flow**, then
**Information flow**. Diana supplies recorded workflow data and measurements.

## Views and selection

The call tree displays recorded ownership. The workflow canvas displays one
operation per node. Timeline / Gantt uses recorded intervals. Selection and
original event details persist across views. Each compact view identifies the
events it omits.

In agent lanes, **Aggregate repeated operations** groups matching operation
kind/name within one recorded agent identity. Each member and projected
relationship remains inspectable. Derived relationships retain their own style.

Close details to retain selection, use **Clear selection** to remove it, and
**Show event details** to reopen it. Arguments, return values, sender/recipient
and captured message text appear in the shared panel.

## Search and deep links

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

## Scores and missing measurements

The summary uses Diana's canonical `score_kind` and `benchmark_metrics`.
Continuous runs retain token, cost and time accounting, with null binary
correctness/rate fields. Missing measurements appear as Unknown. Recorded zero
values remain zero.

## Recorded examples and verification scope

![Recorded ownership call tree](assets/workflow-call-tree.png)

![Recorded clocks and selected agent interval](assets/workflow-timeline.png)

These screenshots come from the recorded installed-wheel browser checks.
Provider request clocks and native agent/tool clocks measure distinct intervals.
The [dated verification record](history/workflow-inspection-20261113.md) contains
commands, counts, provider revisions and the remaining scope of Diana issue #152.
