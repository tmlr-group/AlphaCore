# Workflow inspector verification records

These records describe the candidates and measurements at the original dates.

## Author verification


On A100 CPU, 40 frontend tests, build/lint, 15 source HTTP tests and the same 15 tests over non-editable wheels passed. A real browser reopened saved multi-agent AIME, ordinary OpenCode AIME and Terminal OpenClaw workflows through installed wheels; all three inspection modes fit a 450px page. No model calls or GPU work were started. This check covers saved-run inspection. Bio, live runs, indexing, search and media need separate validation.

The screenshots below come from the installed-wheel browser check, not constructed multi-agent data.

![Recorded ownership call tree](../assets/workflow-call-tree.png)

![Independent recorded clocks and selected agent interval](../assets/workflow-timeline.png)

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

## Search and deep-link verification

Real acceptance uses two saved K562/P53 Bio executions. The server-side acceptance receipt records input digests and browser checks.
No raw evidence, screenshots or reports are bundled into this repository or copied
to the local client. See Diana docs/workflow-bio-inspection.md for provenance limits.
This increment remains partial work on #152; it does not implement live ingestion,
cross-run indexed/cohort search or all large-trace/media inspection requirements.
