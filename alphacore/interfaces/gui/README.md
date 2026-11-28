# Alpha workbench

This independently packaged interaction application owns the existing browser
assets, loopback HTTP boundary, and launcher. It composes Apollo's versioned
`alphaapollo.task_service.api` service. Apollo owns sessions, conversations,
execution, model lifecycle, authorized projections, and durable running data.
The Core foundation does not import this application or any business backend.

Install the GUI and Apollo wheels from the same validated system combination,
then run `alpha-workbench --registry registry.json --state tasks`. The default
port is selected by the OS; use the exact loopback URL printed on startup.
The GUI package alone supports `alpha-workbench --help`. No backend imports or
model downloads are performed for help.

The `apollo` extra in GUI 0.2.5 admits Apollo 0.3.0 (`>=0.3.0,<5.0.0.dev0`) and
retains historical canonical Apollo 3.x/4.x development wheels. The workbench
still requires Apollo's public task-service API version 1.

HTTP authentication, same-origin controls, body limits, and asset contents are
preserved from Apollo `045f5dbc`. The backend exposes authorized resources and
mutations. The GUI uses the Apollo API for task state and approval decisions.

Enable the optional Improve page for one existing Hebe run with
`alpha-workbench --registry registry.json --state tasks --hebe-repository ./ledger --hebe-run RUN_ID`.
Install the compatible Hebe wheel in that workbench environment. The page reads
public history and records a version choice with a reason and the expected
current version. Hebe validates and persists the selection. Run uses the
Apollo-only profile when the Hebe flags are omitted.

This is one P8 migration slice. Existing domain CLI migration and final combined acceptance remain follow-up
work.

## Validation

On 2026-11-04 (Asia/Hong_Kong), 22 HTTP/provider tests passed on Mac arm64 and
all 53 existing Chrome regression scenarios passed with Node 24.22.1 and
pnpm 11.25.0. Browser fixtures replace service responses; they validate
interaction behavior rather than live model execution.

The standalone wheel check passed without any backend installed. A separate
installed-wheel check against Apollo `dc042266` exercised actual startup,
authentication, bootstrap/task resources, business rejection, SIGTERM cleanup,
and reopening the same state directory. Run `scripts/check_apollo.py` with the
Python interpreter that has both candidate wheels installed. Full live-model
journeys and final combined installation acceptance remain additional gates.

## Evaluation dashboard

`alpha-evaluation-dashboard` serves the existing Diana React application over
`alphadiana.evaluation_service.api` version 1. Missing canonical providers and
incompatible APIs are reported directly; historical module paths are not loaded.
Install the GUI `evaluation` extra and the
compatible Diana wheel with its `analysis` extra. Explicit data paths are
recommended for installed packages:

```bash
alpha-evaluation-dashboard --results-dir ./results --configs-dir ./configs
```

Core owns HTTP, forms, browser assets and launchers. Diana owns evaluations,
credential resolution, saved jobs, resume/deploy policy and canonical analyses.
Every app instance has separate service objects. Shutdown closes only its own
analysis workers. Launch the dashboard with the Core entry point above.

The original frontend source and npm lock were moved from Diana e5038d3a. Run
`npm ci`, `npm run lint`, and `npm run build` in `evaluation-frontend`; the build
writes the wheel's `evaluation/web` assets. Node is unnecessary at runtime.

For frontend development, start the dashboard backend from the repository root
in an environment with the GUI and Diana installed:

```bash
ALPHADIANA_FRONTEND_PORT=5173 alpha-evaluation-dashboard \
  --results-dir ./results --configs-dir ./configs --port 8000
```

In a second terminal, from the repository root, start Vite:

```bash
cd alphacore/interfaces/gui/evaluation-frontend
npm ci
VITE_BACKEND_PORT=8000 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open `http://127.0.0.1:5173`. Vite proxies `/api` to the dashboard backend.
If a port is occupied, change the backend's `--port` and `VITE_BACKEND_PORT`
together, or change Vite's `--port` and `ALPHADIANA_FRONTEND_PORT` together.
`--strictPort` keeps the Vite port aligned with the dashboard's allowed
development origin.

The migrated frontend build and ESLint passed. Thirty-seven service, HTTP,
compatibility, real analysis worker/export, abrupt parent exit and permission
race cases passed on Python 3.13.18/macOS arm64. The constructed saved records
exercise analysis and persistence without solver calls. An exiting process-group
EPERM is ignored only after the child is reaped and a read-only group probe proves
the group disappeared; permission failures for live/residual groups remain errors.
Installed-wheel browser acceptance is a separate recorded gate.

That gate subsequently passed with GUI `678b8894`, Diana `31d60d39` and Core
`7aad345` wheels in an isolated Python 3.13.18 environment. Chrome
156.0.8078.80 selected the constructed saved run, submitted a real analysis,
displayed six generated figures, downloaded the ZIP, and reopened the same
analysis after a real server restart. Canonical reports and source hashes stayed
identical; only one analysis was persisted. Desktop and a fresh 390-pixel browser
context were visually checked; the latter recorded content width equal to its
viewport. Reusing the desktop context for a narrow full-page capture produced a
compositor artifact, so the driver uses an independent narrow context.

Use Node.js with Corepack and an installed Google Chrome. Install the
browser-test dependencies from the lockfile in `browser-tests`. From `alphacore/interfaces/gui`,
run the check with the isolated Python interpreter that contains the wheels
and choose an output directory that does not exist yet.

```bash
(cd browser-tests && corepack pnpm install --frozen-lockfile)
python scripts/check_evaluation.py --node "$(command -v node)" \
  --driver browser-tests/evaluation-live.mjs --output NEW_DIRECTORY
```

The driver verifies installed origins and package RECORDs, retains process
logs/screenshots/downloads, and confirms graceful app shutdown. Evidence
labels include `installed-evaluation-browser` and
`installed-evaluation-browser-narrow`. This does not establish live ROCK or model
evaluation behavior.

### Saved workflow inspection

The evaluation dashboard's workflow panel offers a recorded-ownership call tree,
an operation canvas, a timeline, and the full evidence graph. Selecting an event
keeps its original ID when changing views; close the details drawer to retain
the selection, or use Clear selection. If a compact view omits that event, it
says so rather than substituting another event by order. Missing time alignment
remains Unknown.

The canvas defaults to one node per operation. In agent lanes, Aggregate repeated
operations merges repeated kinds/names only within an explicit agent identity.
Group details list the original operations, each with its own evidence and usage.
Group links summarize original projected dependencies; recorded and derived links
remain separate. Structural cycles in this mode do not describe elapsed time.
Unknown actors are not merged by matching names, and neither aggregation nor the
tree supplies missing information-flow dependencies.

## Recorded-run replay

`alphacore_gui.replay` owns the recorded-run HTTP viewer, rendering components,
URL selection state and packaged static assets extracted from Apollo's demo.
An Apollo example launcher supplies a `ReplaySource` containing read-only
discovery, BIO/Math/VLA projection and validated media-resolution callbacks.
Call `render(..., source=source)` for an in-memory page or
`serve(..., source=source)` for the loopback viewer. The GUI never imports a
backend checkout or accesses domain data through an implicit sibling path.
Domain calculations, fixtures and replay bundles remain owned by Apollo.

The default bind remains `127.0.0.1:7860`; a wider interface is an explicit
operator choice. This viewer displays local paths and is intended for trusted
recorded data. Asset paths use an allowlist and media access is validated by the
injected domain resolver.

## Canonical provider requirement

Starting with 0.2.0, use Apollo 4.x for the workbench and Diana 0.2.x for the
evaluation dashboard, from the approved offline combination. Historical
provider modules are not loaded. Optional provider extras declare the supported
version ranges without making the base GUI depend on a business package.
See [the migration map](../../../docs/migrations/canonical-only-clients.md).

Saved workflow inspection, search and source-bound links are documented in the [workflow inspection guide](docs/workflow-inspection.md).
