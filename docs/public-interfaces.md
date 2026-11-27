# Alpha systems interface index

Install the provider and consumer wheels from the same verified combination.
Check the API version at optional application boundaries and record the package
identities with the resulting task, evaluation or optimization run.

## Shared runtime and applications

AlphaCore owns the shared mechanisms below. Apollo owns task admission,
prompts, grants and recovery. Diana owns data preparation, evaluator admission,
scoring and evidence. Hebe owns optimization, selection and promotion.

| Provider and entry point | Consumers and contract |
| --- | --- |
| `alphacore.generation` | Apollo and Diana pass `GenerationRequest` and receive `GenerationResponse`. Provider-native usage and token facts can be absent. The caller selects endpoints, model and profile policy. Cooperative cancellation stops new dispatch and releases owned transport when possible. A remote request can remain unresolved. |
| `alphacore.execution`, `alphacore.environments`, `alphacore.execution.process_records` | Apollo and Diana provide the tool registry, permissions, workspace and environment. Diana and Hebe supply their own process-record schema and cleanup authority. Process cleanup uses PID and creation time. A failed stop leaves its ownership record for retry. |
| `alphacore.execution.owned_process.ChildExitObserver` | Observe an exclusively owned, unreaped child on Linux/macOS. `attach(pid)`, `wait(timeout, args)` and `close()` let an asynchronous resource owner retain group identity until its final cleanup and reap; the observer never signals or reaps the child. |
| `alphacore.execution.owned_process.run_process_group` | Apollo can execute a command in a newly owned Linux or macOS session. The sole reaper returns the leader's status or raises the operation failure after settlement. Unconfirmed cleanup raises `ProcessGroupCleanupError`. Version 2 provides cancellation. Version 3 adds opt-in group-wide TERM grace and a callback after observing the leader's exit. |
| `alphacore.memory` | Apollo supplies project and run scopes, retention policy and provider lifecycle. Callers selecting optional persistence or embeddings install the matching extra. Existing persisted metadata names remain part of the compatibility contract. |
| `alphacore.storage` and `alphacore.security.package_verification` | Apollo, Diana and Hebe use bounded file reads, atomic publication, file leases and installed-package evidence. The caller owns the directory and record schema. File leases coordinate cooperating local writers. Fsync failure after replacement can leave a visible completed record. A measured wheel RECORD establishes installed consistency. The consuming application still decides which digest is trusted. |
| `alpha-workbench`, `alpha-evaluation-dashboard`, `alpha-tui`, `qpool` and the Core CLI scripts | Separately installed packages own these entry points. Workbench checks `alphaapollo.task_service.api.WORKBENCH_API_VERSION == 1`. The evaluation dashboard checks `alphadiana.evaluation_service.api.DASHBOARD_API_VERSION == 1`. Optional Improve views use Hebe's public run history. Use the entry point's `--help` and install the selected backend. The foundation can be installed alone. |

For a minimal storage example, use a directory owned by the caller. The lease
file has a persistent pathname. Readers and writers agree on the application
record format independently of Core.

```python
from pathlib import Path

from alphacore.storage import FileLease, atomic_json, read_bytes

root = Path("results").resolve()
root.mkdir(exist_ok=True)
with FileLease.acquire(root / "state.lock"):
    atomic_json(root / "state.json", {"status": "completed"})
record = read_bytes(root, "state.json", limit=4096)
```

## Apollo task execution for Diana

Select Diana's `apollo` harness with `config_path` and `output_root`, and
install the matching `alphadiana[apollo]` combination. The harness checks
`alphaapollo.execution.EXECUTION_API_VERSION == 1`, loads the Apollo recipe
and calls the equivalent operation below.

```python
from pathlib import Path

from alphaapollo.execution import RunControl, execute_problem, load_run_config

result = execute_problem(
    load_run_config(Path("public-task.yaml")),
    task_id="example-1",
    problem="What is 2 + 2?",
    output_dir=Path("runs/example-1"),
    control=RunControl(),
)
```

Version 1 takes an opaque task ID and public problem text. It accepts one
sample in an absent or empty output directory and rejects private task
payload, scoring, grading and memory bindings. Apollo returns an
`ExecutionResult` with final answer, status, usage, workflow result and
trajectory path. Diana owns scoring and projects the run into
`alphadiana.apollo-response.v1`. Incomplete or failed execution retains
diagnostic artifacts and becomes an agent error. Diana's in-process adapter
rejects attachments and strict filesystem isolation. Retry a public task in
a new output directory. Apollo's separate task service owns session recovery.

## Diana evaluation evidence for Hebe

Hebe selects Diana for methods that request it. The native agent's result
can carry a capture payload. Parse it using Diana's versioned provider port.

```python
from alphadiana.harness.capture import NATIVE_CAPTURE_API_VERSION, TrainingCapture

assert NATIVE_CAPTURE_API_VERSION == 1
capture = TrainingCapture.from_dict(payload)
```

Diana produces capture and scoring evidence. Hebe binds it to the evaluation
request, expected runtime identity, selected metric and artifact lineage.
For a verified evaluator, Hebe checks the installed Diana file map against
Hebe's approved pin and anchor before worker execution. Source snapshots can
support development search. Protected promotion requires verified evidence.
An invalid evaluation remains a failed or unavailable observation. A protected
calibration or holdout judgment stays within Diana. Historical evidence remains
bound to its original runtime identity. Replaying it needs that environment or
an explicitly new run with a new identity.
