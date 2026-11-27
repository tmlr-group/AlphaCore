# AlphaCore

**The shared runtime library and client applications for AlphaApollo, AlphaDiana and AlphaHebe.**

The `alphacore` Python library provides the runtime mechanisms the three systems
share. This repository also ships independently installable CLI, browser,
terminal, and inference gateway packages.

[Installation](INSTALL.md) · [Quickstart](#quick-start) · [Documentation](docs/README.md) · [Public interfaces](docs/public-interfaces.md) · [Development](#development-and-validation)

[How it fits together](#how-it-fits-together) · [Shared foundations](#shared-foundations) · [Applications and serving](#applications-and-serving) · [Repository layout](#repository-layout)

## How it fits together

AlphaApollo runs tasks, AlphaDiana measures performance, and AlphaHebe
optimizes artifacts and models. Each selects the AlphaCore mechanisms needed
by its workload. The dashed arrows show these library dependencies. The
[Shared foundations table](#shared-foundations) maps each example to its
capability section below.

```mermaid
---
config:
  flowchart:
    rankSpacing: 36
    nodeSpacing: 24
    padding: 12
    wrappingWidth: 225
---
flowchart TB
    accTitle: AlphaCore shared runtime architecture
    accDescr: AlphaApollo reuses model adapters, sandbox tools, scoped memory, episode contracts, snapshots, and recovery identity. AlphaDiana reuses inference and container adapters, robotics and STATE contracts, storage, and workspace access. AlphaHebe reuses a Hugging Face generation actor, worker supervision, file leases, and package identity checks. AlphaCore supplies these shared mechanisms.

    APOLLO["<b>AlphaApollo</b><br/>Task execution and reasoning<br/><br/>Model adapters · sandbox tools<br/>Scoped memory · episodes<br/>Snapshots · recovery identity"]
    DIANA["<b>AlphaDiana</b><br/>Benchmarks and scoring<br/><br/>Inference · Podman controls<br/>Robot records · STATE receipts<br/>Research storage · access"]
    HEBE["<b>AlphaHebe</b><br/>Optimization and training<br/><br/>Hugging Face rollout actor<br/>Worker supervision · file leases<br/>Evaluator package checks"]
    CORE["<b>AlphaCore</b><br/>Shared Python runtime"]

    APOLLO -.-> CORE
    DIANA -.-> CORE
    HEBE -.-> CORE

    classDef application fill:#edf3fb,stroke:#6882a5,color:#192d49
    classDef evaluation fill:#edf5ef,stroke:#658770,color:#1a3524
    classDef improvement fill:#f1ebf8,stroke:#856a9b,color:#362344
    classDef foundation fill:#efeef2,stroke:#766e81,color:#292332,stroke-width:2px
    class APOLLO application
    class DIANA evaluation
    class HEBE improvement
    class CORE foundation
```

For a Workbench tool request, AlphaApollo checks the task grant and handles
operator approvals. An allowed call can reach AlphaCore's `bash` executor or
an AlphaApollo domain executor.
[Tool execution in an AlphaApollo task](#tool-execution-in-an-alphaapollo-task)

## Shared foundations

| Section | [AlphaApollo](https://github.com/tmlr-group/AlphaApollo) | [AlphaDiana](https://github.com/tmlr-group/AlphaDiana) | [AlphaHebe](https://github.com/tmlr-group/AlphaHebe) |
| --- | --- | --- | --- |
| [Model generation and inference](#model-generation-and-inference) | Model adapters for reasoning workflows | Research generation and OpenPI inference | Hugging Face actor for verl rollouts |
| [Tools and execution](#tools-and-execution) | `bash`, workspace tools, and sandboxes | Process and container controls for evaluation harnesses | Owned training and evaluation workers |
| [Memory](#memory) | Scoped workflow and project memory | — | — |
| [Environments](#environments) | Tool environment lifecycle and robotics episodes | Robotics records and Bio STATE receipts | — |
| [Storage and evidence](#storage-and-evidence) | Workspace snapshots and trajectory artifact references | Atomic research records and SQLite snapshots | File leases for jobs and checkpoint writes |
| [Identity and access](#identity-and-access) | Package identity checks for task recovery | Workspace principals and configured HTTP callouts | Installed-package checks for the AlphaDiana evaluator |

### Model generation and inference

- **Request and response contracts.** `GenerationRequest` carries messages,
  model, sampling settings, and any authorized tool schemas. A
  `GenerationResponse` reports generated text, structured tool calls, and
  usage when available. AlphaCore preserves native token IDs and log probabilities
  when the provider returns them. The application owns model and endpoint
  selection and admission policy. [Generation contract](docs/generation-boundary.md)
- **Provider adapters.** AlphaCore supports OpenAI-compatible endpoints, Codex
  subscription transport, and a caller-supplied verl token client.
  [Provider adapters](alphacore/generation/backends/)
- **Managed generation.** The opt-in `GenerationDispatcher` shares admission
  across synchronous, asynchronous and batch calls to OpenAI-compatible and verl
  backends. Unresolved requests retain capacity until completion is confirmed.
  [Generation dispatch](docs/generation-dispatch.md)
- **Local and robotics inference.** The optional Hugging Face actor loads
  weights and runs batched generation on the selected device. The OpenPI client
  connects to a vision-language-action policy, with bounded readiness,
  inference, and cleanup. [Hugging Face actor](docs/huggingface-extraction.md) ·
  [OpenPI client](alphacore/generation/vla/)

### Tools and execution

AlphaCore provides seven built-in execution adapters. The application selects which
ones are registered and model-visible, grants access, and supplies a
workspace, execution backend and limits.

| Tool ID | What it does |
| --- | --- |
| `bash` | Executes a shell command through the supplied sandbox backend. Streams output and supports cancellation when the backend supports streaming. |
| `read` | Reads a UTF-8 workspace file with bounded output and optional line ranges. |
| `write` | Writes or replaces a workspace text file. |
| `edit` | Replaces an exact text match in a workspace file. |
| `grep` | Searches workspace file contents. |
| `find` | Finds workspace paths by glob. |
| `ls` | Lists entries in a workspace directory. |

[`BashTool`](alphacore/execution/tools/builtins/_shell/bash.py) and the
[workspace file adapters](alphacore/execution/tools/builtins/files.py) give
these tools a shared result format. `ToolCatalog` resolves the tool ID and
validates an explicit schema before a backend is acquired. `ExecutionContext`
carries caller-owned time and step limits, and `ToolCallRecord` captures the
result and any artifact references. Workspace file workers require `python`
on the selected backend's PATH. [Tool contracts and registry](alphacore/execution/tools/)

AlphaCore also supplies the following execution mechanisms.

- **Shared resource admission.** A process-local execution owner manages
  resource limits, conflicting claims, cancellation and physical settlement.
  It is available in the foundation package. [Execution concurrency](docs/execution-concurrency.md)
- **Python and workspace execution.** `LocalSubprocessBackend` runs trusted
  Python in a temporary working directory with time and supported host resource
  limits. Sandboxes can use Docker or rootless Podman. AlphaApollo owns the Python
  tool's admission policy, preimports, and result conventions. [Execution boundary](docs/execution-boundary.md)
- **Process and container lifecycle.** AlphaCore checks process identity using PID
  and creation time and provides bounded termination and cleanup for owned
  processes. Docker and Podman mechanisms handle container lifecycle and
  explicit port, proxy, and GPU settings. [Owned processes](docs/process-extraction.md) ·
  [Container runtime](docs/container-runtime.md)
- **Web and PDF.** Bounded HTTP fetching, URL and redirect checks, HTML text
  extraction and PDF parsing are building blocks for application tools. The
  application supplies web search providers, credentials and the tool catalog.
  PDF parsing uses the `pdf` extra. [Web transports](alphacore/execution/tools/web/)
- **MCP.** Register a caller-selected tool catalog with a dispatch bridge and
  result projector. The separate workspace MCP server exposes authorized AlphaDiana
  workspace operations using a configured HTTP client. Both use the `mcp`
  extra. [Tool MCP bridge](alphacore/execution/tools/mcp.py) · [Workspace MCP](alphacore/workspace_mcp.py)

<a name="tool-execution-in-an-apollo-task"></a>

#### Tool execution in an AlphaApollo task

AlphaApollo enforces the configured tool grant for each of these calls. When a
Workbench task requests operator approval, the operator's decision is
handled by AlphaApollo's task service. The grant allows the call to reach a
registered executor.

| Tool | Who grants access | Who implements the executor | Where the work happens |
| --- | --- | --- | --- |
| `bash` | AlphaApollo's configured workspace tool grant. | AlphaCore's `BashTool` hands the command to the sandbox backend supplied by AlphaApollo. | The shell command runs in the selected sandbox. [Bash executor](alphacore/execution/tools/builtins/_shell/bash.py) |
| CGAL (`cgal_surface_remesh`) | AlphaApollo's configured math tool grant. | AlphaApollo's `CgalSurfaceRemeshTool` launches Podman directly with the task workspace mounted. | CGAL remeshes the surface inside the configured container. [CGAL executor](https://github.com/tmlr-group/AlphaApollo/blob/main/alphaapollo/domains/math/tools/cgal.py) |
| `control_arm` | AlphaApollo's configured robotics tool grant for the active episode. | AlphaApollo's `DirectPoseTool` validates the target pose and calls the episode with a typed `RobotAction`. | The selected simulator or robot service applies the action. With AlphaCore's remote backend, AlphaCore sends the `robot.execute` RPC. [Arm executor](https://github.com/tmlr-group/AlphaApollo/blob/main/alphaapollo/domains/robotics/tools/control_arm.py) · [Remote backend](alphacore/environments/robotics/remote.py) |

### Memory

Memory entries carry a kind (`claim`, `result` or `failure`), provenance, and
a namespace, task and run. Run-lifetime entries are visible only in the same
namespace, task and run. Persistent entries can be recalled by another run of
the same task and namespace when the entry is available in the reader's
store. The lifetime controls visibility. The configured provider supplies
durability. Applications authorize scopes and decide what to retain.

| Mechanism | How it works |
| --- | --- |
| `WorkingMemory` | In-process semantic retrieval over scope-filtered entries. Writes use exact entry IDs, and callers can use `dedup()` to check semantic similarity. The default hashing embedder runs locally. Use an injected embedder or `SentenceTransformerEmbedder` via `memory-embeddings` for a different embedding model. |
| Lexical recall and `grep_stm` | `TieredMemory` can perform bounded text recall over visible working and provider entries. The separate `grep_stm.grep` helper takes explicit transcript, memory or file sources and returns bounded matches and locators. |
| `Mem0MemoryAdapter` | Optional durable backend in the `mem0` extra. It writes the exact caller-selected content, filters by scope and verifies entry identity before recall. `MemoryBackendRegistry` supports other explicitly registered providers. |
| `TieredMemory` | Combines semantic, lexical and procedural retrieval through one interface. An optional persistent provider stores entries and supplies extra recall candidates. The read-only `ProceduralMemory` interface lets an application supply its own skill lookup. |

Working, tiered, and Mem0 memory support expiry and exact deletion. AlphaApollo owns
its workflow journals, scratchpads, and memory composition. An application can
provide runtime skill lookup through the read-only `ProceduralMemory` interface.
The default `NullProceduralMemory` returns no skills. [Memory contract](docs/memory-boundary.md) ·
[Memory implementation](alphacore/memory/)

### Environments

AlphaCore shares the contracts for initializing and stepping an environment episode
and the adapters needed by specific domains. Application profiles select the
task, simulator or service, action budget and result interpretation.

| Environment or mechanism | What AlphaCore provides |
| --- | --- |
| **General episode lifecycle** | `BaseEnvironment`, `EnvironmentContext`, `EnvironmentTransition` and `EnvironmentSession` describe initialization, observations, transitions, terminal state and cleanup. `ToolEnvironment` adds bounded invocations, optional preflight and an audit record around a supplied tool executor. |
| **Robotics episodes** | Shared task, observation, action, reset and transition records. Includes action-capability matching, pose and image geometry, camera/depth handling and episode recording. |
| **Local MuJoCo and remote robots** | `MujocoScene` and `MujocoEpisode` run an explicit headless scene with bounded simulator steps through `robotics-mujoco`. `RemoteBackend` and `HttpRobotRpcTransport` connect to a configured remote backend. The optional `robotics-media` extra supplies image and video dependencies. |
| **Robotics benchmark inputs** | Shared source pins cover LIBERO/LIBERO-Pro, RoboCasa/RoboSuite, RoboDojo and VLABench. AlphaCore provides a guarded LIBERO initial-state loader. AlphaApollo owns task execution and simulator configuration. AlphaDiana owns benchmark tasks and scoring. [Source pins](alphacore/environments/robotics/versions.json) |
| **Bio/STATE** | The `bio` extra supplies digest-checked model, checkpoint and runtime bindings and verifies state-inference receipts. AlphaDiana owns dataset mappings and splits. The executing application selects the model, recipe and seed. |

[Environment contracts](docs/environment-contracts.md) · [Robotics source](alphacore/environments/robotics/) · [Bio source](alphacore/environments/bio/)

### Storage and evidence

- **Workspace files and snapshots.** AlphaCore supplies file leases, bounded reads,
  atomic JSON writes, workspace snapshot and restore, and coordinated SQLite
  snapshots. Applications select authorized roots, record schemas, and
  retention. [Storage contract](docs/storage-boundary.md) ·
  [Workspace snapshotter](alphacore/execution/workspace/snapshot.py) ·
  [SQLite snapshot helper](alphacore/sqlite_snapshot.py)
- **Artifacts and shared formats.** In-memory and on-disk stores address
  artifacts by content digest. A tool can keep large output as an artifact and
  return a bounded observation with a reference. AlphaCore also supplies shared
  artifact and tool-call records, JSON codecs, immutable maps, text extraction,
  and model-visible media limits. [Artifact store](alphacore/artifacts/store.py) ·
  [Artifact records](alphacore/artifacts/schemas.py) · [Media limits](alphacore/media.py)

The [published AlphaCore 0.1.4 build](docs/development/compatibility.md#mac-metal-20261115-cef5e2ef1d22)
also includes typed observation and trace records, configured HTTP object and
observation destinations, gateway response identity capture, and an optional
rootless Podman profile for Langfuse storage. [0.1.4 service guide](https://github.com/tmlr-group/AlphaCore/blob/16435f677648fb8239fe5eb8738fde25d385a419/docs/langfuse-services.md) ·
[0.1.4 source](https://github.com/tmlr-group/AlphaCore/tree/16435f677648fb8239fe5eb8738fde25d385a419/src/alphacore)

### Identity and access

- **Package and artifact identity.** AlphaCore computes streaming SHA-256 digests
  and measures installed package files against wheel RECORD metadata. The
  deployment manifest supplies the trusted wheel identities.
  [Package measurement](alphacore/identity.py) ·
  [Manifest and approval boundary](docs/package-combinations.md#manifest-and-approval-boundary)
- **Workspace access and callouts.** The local access store manages workspace
  membership, roles, expiring sessions, and revocable service credentials.
  Bounded HTTP callouts use explicitly configured destinations and credential
  references. [Workspace access](alphacore/access.py) ·
  [HTTP callouts](alphacore/callouts.py)

## Applications and serving

<a name="run-a-command-open-a-workbench-or-serve-inference"></a>

The base `alphacore` library has no mandatory runtime dependencies. Install
the separate application package for the interface you need. Live task,
evaluation, and optimization operations require the compatible backend.

| What you want to run | Install and start |
| --- | --- |
| **Command line** | Install `alphacore-cli`. Start with `alpha --help`. Add the owning backend to run an AlphaApollo workflow (`alpha-workflow`), AlphaDiana evaluation (`alpha-eval`) or AlphaHebe optimization (`alpha-optimize`). [CLI guide](alphacore/interfaces/cli/README.md) |
| **Browser workbench or evaluation dashboard** | Install `alphacore-gui`. Use `alpha-workbench` with AlphaApollo and a project registry, or `alpha-evaluation-dashboard` with AlphaDiana and config/results paths. A configured AlphaHebe ledger enables Improve. [Browser guide](alphacore/interfaces/gui/README.md) |
| **Terminal workbench** | Install `alphacore-tui` and run `alpha-tui` against the local browser services, or open an exported AlphaHebe history. `alpha-workbench-op` exposes common service operations as JSON. [Terminal guide](alphacore/interfaces/tui/README.md) |
| **Inference gateway** | Install `alphacore-serving` to compose the optional OpenAI-compatible ASGI gateway. Configure authentication and model replicas, then manage explicit admission, draining and controller recovery. [Serving guide](alphacore/serving/README.md) |

The [installation guide](docs/getting-started.md#choose-an-installation)
records which wheels and extras each path needs. Use the
[artifact distribution guide](docs/artifact-distribution.md) for a verified
release download and local constraints, and the
[compatibility register](docs/development/compatibility.md) for the measured
platform and workload of a particular combination.

## Quick start

This example installs the foundation with the `memory` extra and exercises
scoped recall. Use Python 3.10+ and uv from the AlphaCore checkout. The example uses
the local hashing embedder and a fresh virtual environment.

```sh
quick_root="$(mktemp -d)"
python3 -m venv "$quick_root/env" &&
uv pip install --python "$quick_root/env/bin/python" -e '.[memory]' &&
"$quick_root/env/bin/python" -I - <<'PY'
from alphacore.memory import (
    MemoryEntry, MemoryKind, MemoryProvenance, MemoryScope, WorkingMemory,
)

scope = MemoryScope(namespace_id="demo", task_id="trial", run_id="run-1")
entry = MemoryEntry(
    kind=MemoryKind.RESULT,
    content="The checkpoint loaded successfully.",
    scope=scope,
    provenance=MemoryProvenance(actor_id="solver", source_event_id="event-1"),
)
memory = WorkingMemory()
memory.write(entry)
assert memory.query("checkpoint loaded", reader=scope, top_k=1) == (entry,)

other_run = MemoryScope(namespace_id="demo", task_id="trial", run_id="run-2")
assert memory.query("checkpoint loaded", reader=other_run, top_k=1) == ()
print(entry.content)
PY
```

Success prints `The checkpoint loaded successfully.` The second assertion
checks that a run-lifetime entry stays scoped to its original run. The
[foundation-only smoke](docs/getting-started.md#run-the-foundation-smoke) tests
a base install with no runtime extras.

## Repository layout

```text
alphacore/                  Shared Python foundation, adapters and packaged schemas
alphacore/interfaces/cli/   Standalone CLI dispatch, command formatting and tests
alphacore/interfaces/gui/   Standalone loopback HTTP services and browser assets
alphacore/interfaces/tui/   Standalone terminal workbench and JSON operation client
alphacore/serving/           Optional inference gateway, pool and controller
tests/                      Foundation contracts, provider checks and live opt-ins
scripts/                    Build, validate and install first-party wheel sets
release/                    Selected wheel manifests and transport descriptors
docs/                       Contracts, operating guides, migrations and run evidence
.agents/skills/             Shared development workflows
.github/                    CI and release automation
pyproject.toml              Foundation build configuration and optional dependencies
```

The CLI, GUI, TUI and serving gateway each have their own build configuration.
Their source trees are excluded from the foundation distribution and from the
foundation's editable content inventory.

## Development and validation

Activate a fresh environment, install the foundation's `dev` extra and select
any provider extras required by the change. Application tests and frontend builds
live alongside their packages.

```sh
uv pip install -e '.[dev]'
python -m pytest tests -q -ra
ruff check alphacore tests scripts
ruff format --check alphacore tests scripts
python scripts/check_wheel.py
```

For a cross-repository validation, record the actual source revisions, wheel
hashes, platform and workload. Use the
[repeatable Quickstart checks](docs/getting-started.md#repeat-the-default-quickstarts)
for the documented default paths. Find contract details, troubleshooting and
historical records in the [documentation index](docs/README.md).

### Development skills

AlphaCore maintains seven shared development workflows under `.agents/skills/`.
The other Alpha repositories load them from a pinned AlphaCore revision and apply
their own contribution policies. [Development skills guide](SKILLS.md) ·
[Repository-specific checks](docs/development/repositories.md)

| Skill | When to use it |
| --- | --- |
| [`0-propose-action`](.agents/skills/0-propose-action/SKILL.md) | Identify possible work and surface decisions for the developer. |
| [`1-raise-issue`](.agents/skills/1-raise-issue/SKILL.md) | Define a scoped task and its acceptance criteria. |
| [`2-implement-and-deliver`](.agents/skills/2-implement-and-deliver/SKILL.md) | Make, verify and deliver an authorized change. |
| [`3-review-pr`](.agents/skills/3-review-pr/SKILL.md) | Review a specific PR, branch or diff against evidence. |
| [`4-check-code-quality`](.agents/skills/4-check-code-quality/SKILL.md) | Inspect source structure, contracts and test coverage. |
| [`5-clean-up-backlog`](.agents/skills/5-clean-up-backlog/SKILL.md) | Resolve existing work and clarify ownership or blockers. |
| [`6-run-evaluation`](.agents/skills/6-run-evaluation/SKILL.md) | Run a reproducible system verification or research evaluation. |

[Apache 2.0 license](LICENSE) · [Notices](NOTICE.txt)

Native VLA process cancellation and serving options: [integration notes](docs/migrations/native-vla-harness.md).
