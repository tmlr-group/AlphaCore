# AlphaCore

AlphaCore is the shared Python runtime for AlphaApollo, AlphaDiana and AlphaHebe.
It provides model generation, tool execution, environments, memory and storage.
The CLI, browser workbench, terminal workbench and inference gateway install separately.

[Installation](INSTALL.md) · [Documentation](docs/README.md) · [Public interfaces](docs/public-interfaces.md) · [Repository layout](#repository-layout)

## Quick start

From the repository root, use Python 3.10+ and `uv` to install the foundation into a fresh environment.

```sh
quick_root="$(mktemp -d)"
uv venv "$quick_root/venv"
uv pip install --python "$quick_root/venv/bin/python" -e .
"$quick_root/venv/bin/python" -I -c 'import alphacore; print(alphacore.__version__)'
```

This prints the installed Core version. The foundation has no required runtime
dependencies. Install extras for the features you use, or select an approved
bundle for a verified wheel install.
[Installation profiles](docs/getting-started.md#choose-an-installation) · [Foundation smoke test](docs/getting-started.md#run-the-foundation-smoke) · [Approved wheel bundles](docs/artifact-distribution.md)

## How it fits together

| System | Responsibility | Examples of what it uses from Core |
| --- | --- | --- |
| [AlphaApollo](https://github.com/tmlr-group/AlphaApollo) | Solves tasks and runs workflows | Model adapters, sandboxed tools and scoped memory |
| [AlphaDiana](https://github.com/tmlr-group/AlphaDiana) | Prepares data, runs evaluations and scores results | Environment contracts, workspace access and storage |
| [AlphaHebe](https://github.com/tmlr-group/AlphaHebe) | Optimizes workflows and models | Hugging Face generation, process supervision and package identity |

Each system supplies its own configuration, grants and workload policy.
[Public interfaces](docs/public-interfaces.md)

## Shared foundations

### Model generation and inference

`generation/` defines model requests and responses and adapts OpenAI-compatible
endpoints, Codex, verl and OpenPI. The optional Hugging Face runtime loads weights
and runs batched inference on the selected device.
[Generation contract](docs/generation-boundary.md) · [Hugging Face runtime](docs/huggingface-extraction.md)

### Tools and execution

`execution/` provides Bash and workspace tools, process cleanup, concurrency
controls, and local, Docker and Podman sandboxes.
[Execution contract](docs/execution-boundary.md)

<a name="tool-execution-in-an-apollo-task"></a>

#### Tool execution in an AlphaApollo task

Apollo authorizes tool calls and selects the workspace, sandbox and limits.
Core's `BashTool` runs an authorized command through that sandbox.
[Bash executor](alphacore/execution/tools/builtins/_shell/bash.py)

### Memory

`memory/` supports scoped recall within a run or task, with in-process and
optional persistent storage. [Memory contract](docs/memory-boundary.md)

### Environments

`environments/` defines episode lifecycles and shared records for tool, robotics and Bio workloads. [Environment contracts](docs/environment-contracts.md)

### Storage and evidence

Core provides atomic writes, file leases, workspace and SQLite snapshots, and
content-addressed storage for run outputs.
[Storage contract](docs/storage-boundary.md) · [Artifact store](alphacore/artifacts/store.py)

### Identity and access

Core measures installed packages against their wheel records and provides
workspace access controls and configured HTTP callouts.
[Package identity](alphacore/identity.py) · [Workspace access](alphacore/access.py) · [Callouts](alphacore/callouts.py)

## Applications and serving

<a name="run-a-command-open-a-workbench-or-serve-inference"></a>

Choose the package you need. Each guide lists the backend and configuration
for live operations.

| Package | Start here | Guide |
| --- | --- | --- |
| `alphacore-cli` | `alpha --help` | [CLI guide](alphacore/interfaces/cli/README.md) |
| `alphacore-gui` | `alpha-workbench --help` or `alpha-evaluation-dashboard --help` | [Browser guide](alphacore/interfaces/gui/README.md) |
| `alphacore-tui` | `alpha-tui --help` | [Terminal guide](alphacore/interfaces/tui/README.md) |
| `alphacore-serving` | `python -m alphacore_serving --help` | [Serving guide](alphacore/serving/README.md) |

Serving routes OpenAI-compatible requests to deployed model replicas. Use
`qpool` to inspect the pool and request capacity. [qpool command reference](docs/qpool.md)

## Repository layout

```text
alphacore/
├── generation/        Model calls and Hugging Face inference
├── inference/         Legacy Hugging Face import path
├── execution/         Tools, processes, sandboxes and workspaces
├── environments/      Shared environment contracts
├── memory/            Scoped retrieval and persistence
├── artifacts/         Types and storage for run outputs
├── interfaces/        Separate CLI, GUI and TUI projects
├── serving/           Separate HTTP inference gateway project
└── services/          Optional observation service operations
release/               Approved wheel manifests and registry descriptors
scripts/               Build and verify wheels
tests/                  Foundation tests
docs/                   Contracts, installation guides and validation records
```

CLI, GUI, TUI and Serving each have their own `pyproject.toml` and wheel.

## Development and validation

Run the foundation checks in an active virtual environment.

```sh
uv pip install -e '.[dev]'
python -m pytest tests -q -ra
ruff check alphacore tests scripts
ruff format --check alphacore tests scripts
python scripts/check_wheel.py
```

Application tests live beside their packages. The compatibility register records
the revisions, platforms and workloads verified together.
[Repository checks](docs/development/repositories.md) · [Repeat the Quickstarts](docs/getting-started.md#repeat-the-default-quickstarts) · [Compatibility register](docs/development/compatibility.md)

### Development skills

Use the shared development workflows in `.agents/skills/` with the target repository's own policies and test commands. [Skills guide](SKILLS.md)

[Apache 2.0 license](LICENSE) · [Notices](NOTICE.txt)
