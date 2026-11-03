# Alpha workbench

This independently packaged interaction application owns the existing browser
assets, loopback HTTP boundary, and launcher. It composes Apollo's versioned
`alphaapollo.workbench.api` service. Apollo owns sessions, conversations,
execution, model lifecycle, authorized projections, and durable running data.
The Core foundation does not import this application or any business backend.

Install the GUI and Apollo wheels from the same validated system combination,
then run `alpha-workbench --registry registry.json --state tasks`. The default
port is selected by the OS; use the exact loopback URL printed on startup.
The GUI package alone supports `alpha-workbench --help`. No backend imports or
model downloads are performed for help.

HTTP authentication, same-origin controls, body limits, and asset contents are
preserved from Apollo `045f5dbc`. The backend exposes authorized resources and
mutations; the GUI does not read its private state directories. Existing data
locations remain unchanged. Evaluate and Improve views remain unavailable until
their public backend operations are migrated and tested.

This is one P8 migration slice. Existing domain CLIs and the Diana dashboard
remain separate follow-up work; this package does not claim their migration.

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
