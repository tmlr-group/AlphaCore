# Saved workflow inspector

Related: [Diana #152](https://github.com/tmlr-group/AlphaDiana/issues/152) and its paired Diana evidence/measurement PR. This is a native GUI slice, not an installed Langfuse server.

Open a saved run, select Workflow efficiency & information flow, then Information flow. Call tree displays only unambiguous recorded ownership; Workflow canvas defaults to one operation per node; Timeline / Gantt uses comparable recorded intervals. Selection and original event details persist across views. A compact view explicitly identifies omitted events, rather than guessing an equivalent native action.

In agent lanes, Aggregate repeated operations merges matching operation kind/name within a recorded agent identity. The real AIME sample has 11 expanded and 9 aggregated nodes; each member remains individually inspectable, and all 14 projected relationships remain represented. Derived relationships retain their own style. Structural cycles are not elapsed execution, Unknown actors do not merge by matching names, and missing output dependencies stay disconnected.

Close details to retain selection, use Clear selection to remove it, and Show event details to reopen it. Arguments, return values, sender/recipient and captured message text remain readable in the shared panel. Missing measurements are Unknown, not zero. An older Diana provider without workflow methods receives explicit HTTP 501 for these optional endpoints; ordinary dashboard operations retain their contract.

## Author verification

On A100 CPU, 40 frontend tests, build/lint, 15 source HTTP tests and the same 15 tests over non-editable wheels passed. A real browser reopened saved multi-agent AIME, ordinary OpenCode AIME and Terminal OpenClaw workflows through installed wheels; all three inspection modes fit a 450px page. No model calls or GPU work were started. See the paired Diana workflow-pr-validation.md for exact commands, source bases, populations and limits. Full #152 Bio/live/index/search/media acceptance remains open.

The screenshots below come from the installed-wheel browser check, not constructed multi-agent data.

![Recorded ownership call tree](assets/workflow-call-tree.png)

![Independent recorded clocks and selected agent interval](assets/workflow-timeline.png)

The first clock records provider requests; the second records native agent/tool intervals. HTTP overlap peak 3 and native leaf overlap peak 2 are distinct measurements. Neither establishes parallel GPU decoding.

## 2026-11-13 compatibility update

After synchronizing the paired current main baselines, the workflow summary also
shows the canonical score_kind. Continuous runs retain token/cost/time accounting,
but their binary correctness/rate fields are null; valid continuous attempts appear
under the scored cost outcome. The continuous regression uses constructed records,
not a new native Bio run. Real AIME and Terminal inspection remains verified.

The updated paired CPU check passed 563 Diana tests, 27 targeted GUI HTTP/lifecycle
tests, 64 installed-wheel GUI tests and 40 frontend tests, plus build/lint and the
three retained workflow browser scenarios. #152 remains partial; no PR is merged.
