# AlphaCore

AlphaCore lets Python workflows call models, run sandboxed tools, and save
outputs you can inspect later. It is the shared runtime for AlphaApollo,
AlphaDiana and AlphaHebe. Use it as a library or install a separate interface.

[Capabilities](#shared-foundations) · [What you can build](#what-you-can-build) · [Applications](#applications-and-serving) · [Quick start](#quick-start)

## Shared foundations

### Model generation and inference

🔌 **Call an endpoint or load a model.** Use a common API for OpenAI-compatible
endpoints, Codex and verl. Batch requests on a Hugging Face model or connect to
OpenPI for vision-language-action inference.
[Generation contract](docs/generation-boundary.md) · [Hugging Face runtime](docs/huggingface-extraction.md)

### Tools and execution

🛠️ **Run shell commands and workspace tools.** Use built-in Bash and file tools
with local, Docker or Podman sandboxes. Core handles bounded output, cancellation,
and cleanup of owned processes.
[Execution contract](docs/execution-boundary.md)

<a name="tool-execution-in-an-apollo-task"></a>

#### Tool execution in an AlphaApollo task

Apollo checks tool grants and supplies the workspace, sandbox and limits. Core's
`BashTool` runs the authorized command through that sandbox.
[Bash executor](alphacore/execution/tools/builtins/bash.py)

### Memory

🧠 **Recall past work.** Retrieve claims, results and failures within a run.
Configure persistent memory to recall them across runs of the same task.
[Memory contract](docs/memory-boundary.md)

### Environments

🤖 **Run a robotics episode with typed actions and observations.** Step a MuJoCo
scene or connect to a remote robot backend. Core also provides shared lifecycle
contracts for tool environments and records for Bio workloads.
[Environment contracts](docs/environment-contracts.md)

### Storage and evidence

📦 **Keep outputs you can verify later.** Save tool output by content hash, write
run state atomically, or take a workspace or SQLite snapshot. Diana indexes run
observations in its native workspace.
[Storage contract](docs/storage-boundary.md) · [Artifact store](alphacore/artifacts/store.py) · [Workspace capabilities](docs/native-workspace-capabilities.md)

### Identity and access

🔐 **Control workspace access and identify what ran.** Scope access to workspaces,
configure outbound HTTP calls, and verify installed package files against the
wheel's `RECORD`.
[Workspace access](alphacore/security/accounts_and_permissions.py) · [Package identity](alphacore/security/package_verification.py) · [HTTP callouts](alphacore/http_targets/event_delivery.py)

## What you can build

- **A tool-using workflow.** Connect a model, dispatch approved tool calls in a
  sandbox, and attach full tool output to the run as artifacts.
- **An evaluation or optimization loop.** Run several workflow variants against
  the same environment, save their results and record the packages behind each run.
- **A shared inference endpoint.** Put the optional Serving gateway in front of
  deployed model replicas to handle authentication, queues and replica draining.

## How it fits together

| System | What it owns |
| --- | --- |
| AlphaApollo | Task solving, workflows and tool approvals |
| AlphaDiana | Data preparation, evaluations and scoring |
| AlphaHebe | Workflow and model optimization, candidate selection |

The systems build on Core and supply their own workload policy.
[Public interfaces](docs/public-interfaces.md)

## Applications and serving

Each application is a separate wheel. Use its guide to configure the backend.

<a name="run-a-command-open-a-workbench-or-serve-inference"></a>

| I want to… | Package | Command and guide |
| --- | --- | --- |
| Run a workflow, score results or optimize a recipe from the shell | `alphacore-cli` | [`alpha-workflow`, `alpha-eval`, `alpha-optimize`](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/cli/README.md) |
| Run tasks or browse evaluations in a browser | `alphacore-gui` | [`alpha-workbench`, `alpha-evaluation-dashboard`](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/gui/README.md) |
| Use the workbench from a terminal | `alphacore-tui` | [`alpha-tui`](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/tui/README.md) |
| Serve shared model inference over HTTP | `alphacore-serving` | [`python -m alphacore_serving serve --config gateway.json`](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/serving/README.md) |

Use `qpool` to inspect replicas or request capacity.
[qpool command reference](docs/qpool.md)

## Repository layout

```text
alphacore/
├── generation/          Model calls and Hugging Face inference
├── execution/           Tools, processes, sandboxes and working_directories/
├── workspace_client/    Diana workspace HTTP client and MCP tools
├── security/            Account permissions and installed-package verification
├── model_content/       Model content limits and answer extraction
├── storage/             Files, leases, digests and SQLite snapshots
├── http_targets/        Configured event and object delivery destinations
├── environments/        Shared environment contracts
├── memory/              Scoped retrieval and persistence
├── artifacts/           Types and storage for run outputs
├── interfaces/          Separate CLI, GUI and TUI projects
├── serving/             Separate HTTP inference gateway project
├── readonly_mapping.py  Deeply read-only mappings
├── stable_json.py       Stable JSON bytes for comparison and digests
└── trace_encoding.py    OpenTelemetry span and batch encoding
release/                 Approved wheel manifests and registry descriptors
scripts/                 Build and verify wheels
tests/                   Foundation tests
docs/                    Guides, contracts and validation records
```

[Module locations and compatibility](docs/module-layout.md)

## Quick start

Save a run output by content hash, then read it back through its reference.
Run from the repository root with Python 3.10+ and `uv`.

```sh
quick_root="$(mktemp -d)"
uv venv "$quick_root/venv"
uv pip install --python "$quick_root/venv/bin/python" -e '.[records]'
"$quick_root/venv/bin/python" -I - "$quick_root/artifacts" <<'PY'
import sys
from pathlib import Path

from alphacore.artifacts.store import ArtifactStore

store = ArtifactStore(Path(sys.argv[1]))
artifact = store.put(b"completed", type_="tool-output", created_by="quickstart")
ref = store.ref(artifact)
print(ref.id, store.get(ref).decode())
PY
```

The example prints the SHA-256 of the saved output followed by `completed`.
The base library has no required runtime dependencies. The `records` extra
installs Pydantic for typed artifact records.
[Installation profiles](docs/getting-started.md#choose-an-installation) · [Approved wheel bundles](docs/artifact-distribution.md)

## Development and validation

Run the foundation checks in an active virtual environment from the full Git
checkout. The foundation source archive includes current library documentation;
repository-only tools, application guides and historical records use pinned
online links. It does not include the complete development workspace.

```sh
uv pip install -e '.[dev]'
python -m pytest tests -q -ra
ruff check alphacore tests scripts
ruff format --check alphacore tests scripts
```

Application tests live alongside their packages. Check the compatibility
register for tested revisions and workloads.
[Repository checks](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/repositories.md) · [Wheel validation](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/scripts/check_wheel.py) · [Compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md)

### Development skills

Use the shared workflows in `.agents/skills/` with the target repository's own
policies and test commands. [Skills guide](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/SKILLS.md)

[Documentation index](docs/README.md) · [Apache 2.0 license](LICENSE) · [Notices](NOTICE.txt)
