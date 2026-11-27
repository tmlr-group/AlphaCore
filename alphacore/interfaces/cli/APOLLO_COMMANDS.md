# Apollo command applications

Core owns the parsers and terminal/browser presentation for Workflow execution,
Robotics execution and report reconstruction, prompt optimization, trajectory
viewing, and the external-agent diagnostic comparison. Their callable entry
points are `alphacore_cli.workflow`, `robotics`, `robotics_report`,
`workflow_optimization`,
`trajectory_viewer`, and `external_smoke`, each exporting `main(argv=None)`.
The legacy Apollo module commands delegate to these applications.

Apollo retains recipe binding, execution and resource lifecycle, durable
Robotics evidence validation/export, optimization construction and result
persistence, and the external comparison operation. Core loads those public
operations after parsing, so `--help` works without the business packages.
Workflow cancellation, input errors, missing measurement, Robotics abstention,
and missing external CLIs preserve their prior exit codes. The HTML viewer
and its renderer test now have one owner in Core.

Validation on the paired source candidates: ten standalone parser/HTML cases
passed; Apollo's Workflow, Robotics, report, optimization, and actual external
Runtime consumer suite passed 196 cases. Its optional VLA case was then run in
the pinned Python 3.10 OpenPI profile and all four VLA cases passed, with the
exact clean harness checkout and generated build metadata. No live external
agent service or physical simulator was invoked. The comparison tests inject
only the external session and verify actual Runtime closure, private grading,
saved observed output, failure handling, and command exit codes.
