# AlphaCore documentation

Start with the [architecture](../README.md#how-it-fits-together) and
[shared foundations](../README.md#shared-foundations) in the repository README.
Use this index to find the contract, operating guide, or compatibility record
for each AlphaCore capability.

[Cross-repository interface index](public-interfaces.md)

[Install](#install-and-distribute) · [Applications](#applications) · [Foundation](#foundation-contracts) · [Develop](#development-and-troubleshooting) · [Migrate](#migration-and-rollback) · [Evidence](#validation-and-historical-records)

## Install and distribute

| Guide | Use it when you need to… |
| --- | --- |
| [Installation choices and quick start](getting-started.md) | Select a package profile, install into a clean environment and check foundation or CLI outputs. |
| [Repeat the five default Quickstarts](getting-started.md#repeat-the-default-quickstarts) | Execute the marked documentation blocks in fresh environments and retain validated outputs and provenance. |
| [Package combinations](package-combinations.md) | Choose wheels for a consumer profile, validate archives, export local constraints or run a whole-combination installation gate. |
| [Artifact distribution](artifact-distribution.md) | Prepare an offline bundle, fetch verified artifacts, or understand CI candidate and registry publication inputs. |
| [Compatibility register](development/compatibility.md) | Find the measured combination for a profile and check the exact revisions, wheel hashes, platform and workload. |
| [Repository commands](development/repositories.md) | Locate a consumer repository's development policy and validation commands. |

For a deployment, find the combination in the register before installing.
When reviewing a candidate, check its manifest separately from its Python
dependency lock. The manifest binds first-party wheel bytes. The selected
runtime and any GPU, simulator or provider dependencies have their own profiles.

## Applications

### Command line

Read the [AlphaCore CLI guide](../alphacore/interfaces/cli/README.md) for package setup, optional
providers and command families. Follow [improvement commands](../alphacore/interfaces/cli/IMPROVEMENT_COMMANDS.md)
for AlphaHebe run history, optimization and replay. A provider-free help or parsing
check covers the command surface. To exercise an execution path, install the
compatible backend and follow its workload guide.

### Browser and terminal

- [Alpha workbench and evaluation dashboard](../alphacore/interfaces/gui/README.md) covers the
  AlphaApollo Run browser surface, AlphaDiana Evaluate, optional AlphaHebe Improve and the two
  frontend builds. Use a verified provider before opening its service.
  If the old shell launcher loaded custom settings from Diana's
  `scripts/.alphadiana_env` or a `ROCK_PORTS_ENV` file, export those settings in
  the terminal that starts `alpha-evaluation-dashboard`. Pass the existing
  results and configuration directories to the new command.
- [Terminal workbench](../alphacore/interfaces/tui/README.md) covers local URLs, views, approval
  and recovery actions, read-only history and the `alpha-workbench-op` JSON
  client.
- [Installed application acceptance](local-application-acceptance.md) records
  which of the installed app and provider paths were exercised together.

### Shared inference serving

[Serving](../alphacore/serving/README.md) covers package installation,
authentication, explicit replica admission, draining and durable controller
recovery. Its [service mode](../alphacore/serving/README.md#run-a-shared-pool-as-a-service)
runs per-host gateways over shared vLLM engines with load-aware routing, health
eviction and conversation affinity. The [restart witness](refactor/serving-restart-recovery-mac-20261114.md)
records the measured Mac topology and cleanup. [qpool](qpool.md) shows every
local user the pool's replicas, requests and GPUs, and lets them ask for GPUs
without a key. Follow the generation contract below for in-process model
transport.

## Foundation contracts

| Area | Contract | Source |
| --- | --- | --- |
| [Model generation and inference](../README.md#model-generation-and-inference) | Transport and application admission, optional model dependencies and load paths. [Generation boundary](generation-boundary.md) · [Generation dispatch](generation-dispatch.md) · [Hugging Face mechanism](huggingface-extraction.md) | [`generation/`](../alphacore/generation) · [`generation/huggingface.py`](../alphacore/generation/huggingface.py) |
| [Tools and execution](../README.md#tools-and-execution) | Tool dispatch, permissions, process identity, and container lifecycle. [Execution boundary](execution-boundary.md) · [Concurrency and cancellation](execution-concurrency.md) · [Process-group settlement](process-group-settlement.md) · [Owned processes](process-records.md) · [Container runtime](container-runtime.md) · [Podman loopback](podman-loopback-network.md) | [`execution/`](../alphacore/execution) · [`process_records.py`](../alphacore/execution/process_records.py) |
| [Memory](../README.md#memory) | Scope, retention, providers, and shutdown. [Scoped memory](memory-boundary.md) | [`memory/`](../alphacore/memory) |
| [Environments](../README.md#environments) | Initialization, steps, sessions, and tool capabilities. [Shared environment contracts](environment-contracts.md) | [`environments/`](../alphacore/environments) |
| [Storage and evidence](../README.md#storage-and-evidence) | Leases, writes, artifact paths, and snapshots. [Owned storage](storage-boundary.md) | [`storage/files.py`](../alphacore/storage/files.py) · [`artifacts/`](../alphacore/artifacts) · [`working_directories/snapshot.py`](../alphacore/execution/working_directories/snapshot.py) |
| [Identity and access](../README.md#identity-and-access) | Trusted wheel identities, workspace credentials, and configured HTTP destinations. [Manifest and approval boundary](package-combinations.md#manifest-and-approval-boundary) | [`package_verification.py`](../alphacore/security/package_verification.py) · [`accounts_and_permissions.py`](../alphacore/security/accounts_and_permissions.py) · [`event_delivery.py`](../alphacore/http_targets/event_delivery.py) |

For native observation, recovery and inference entry points, see [Workspace capabilities](native-workspace-capabilities.md).
The [workspace MCP contract](workspace-mcp-contract.md) describes service-owned
tool annotations and application trace identities.

## Development and troubleshooting

| Symptom or change | Start here |
| --- | --- |
| A CLI or UI launches but its backend operation is unavailable | Confirm the installed backend distribution and API version using the owning [application guide](#applications). Check the installed closure against the manifest. |
| Wheel names look right but validation fails | Check the manifest SHA-256, selected distribution and wheel directory. Follow [local wheel validation](package-combinations.md#validate-local-wheels) for archive, metadata and RECORD checks. |
| A rootless Podman workload cannot reach a host model service | Review the bounded container profile and its [explicit loopback grant](podman-loopback-network.md). Backend configuration owns endpoint selection. |
| A worker disappears without a terminal result | Read the owning backend's recovery contract and AlphaCore's [owned-process boundary](process-records.md). Confirm the ownership records and observed process identity before acting. |
| You changed a public mechanism or a packaged schema | Run the affected foundation tests, the [wheel check](../README.md#development-and-validation) and the matching consumer contract. |

Use [development skills](../SKILLS.md) to select the contribution workflow and
[repository-specific commands](development/repositories.md) for the target
checkout. `tests/performance/measure_storage.py` measures local storage under
its own fixture. Keep those measurements with their environment and workload.

## Migration and rollback

- [Canonical client migration](migrations/canonical-only-clients.md) lists removed
  imports and commands with their current owners.
- The [four-repository migration map](migrations/shared-components.md) traces the
  execution, evaluation, interaction and training ownership moves.
- [Upgrade and rollback](migrations/upgrade-and-rollback.md) explains how to prepare
  a replacement environment, check state compatibility, and restore an earlier
  verified combination with its matching state.

## Validation and historical records

| Record | Scope |
| --- | --- |
| [Compatibility register](development/compatibility.md) | Canonical index of measured wheel combinations and limitations. |
| [Structural validation](validation) | Revision-bound Mac structure and canonical-only results. |
| [Foundation acceptance](foundation-acceptance.md) and [installed applications](local-application-acceptance.md) | Earlier extraction and application qualification at the recorded candidates. |
| [macOS FP8 measurements](macos-fp8-validation.md) | One model/profile's throughput, context limits and platform scope. |
| [Historical record index](history/README.md) | Revision-bound delivery checkpoints, platform qualification and retained receipts. |
