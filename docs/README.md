# AlphaCore documentation

Start with [installation](getting-started.md), then select the contract or
application guide for your workload. The [architecture](../README.md#how-it-fits-together)
describes the four systems; [public interfaces](public-interfaces.md) describes
their provider and consumer boundaries.

[Install](#install-and-distribute) · [Applications](#applications) · [Contracts](#foundation-contracts) · [Develop](#development-and-troubleshooting) · [Upgrade](#migration-and-rollback) · [Releases](#releases-and-compatibility) · [History](#validation-and-historical-records)

## Install and distribute

| Guide | Purpose |
| --- | --- |
| [Installation and quick start](getting-started.md) | Choose a package profile and check foundation or CLI outputs. |
| [Package combinations](package-combinations.md) | Select exact wheels, validate archives and export installation constraints. |
| [Artifact distribution](artifact-distribution.md) | Retrieve the selected offline bundle or prepare publication inputs. |

Choose a combination by platform and workload in the [compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md)
before installing. A manifest binds first-party wheel bytes; ordinary dependency
inventories, model assets and hardware profiles have their own scope. Matching
package versions alone do not establish compatibility or evaluator trust.

## Applications

Each application is a separate distribution. Its guide names the required
provider and configuration; provider-free help does not qualify a live workload.

### Command line

Use the [CLI guide](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/cli/README.md) for task execution,
evaluation and robotics commands, and [improvement commands](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/cli/IMPROVEMENT_COMMANDS.md)
for Hebe history, optimization and replay.

### Browser and terminal

- [Browser workbench and evaluation dashboard](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/gui/README.md): Apollo Run, Diana Evaluate and optional Hebe Improve.
- [Terminal workbench](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/interfaces/tui/README.md): local service URLs, approval and recovery actions, and history readback.
- [Native workspace capabilities](native-workspace-capabilities.md): observation indexing, scoped evidence access and workspace recovery.
- [Workspace MCP contract](workspace-mcp-contract.md): service-owned permissions, tool annotations and trace identity.

When migrating an old dashboard shell launcher, export settings previously read
from Diana's `scripts/.alphadiana_env` or `ROCK_PORTS_ENV` before starting
`alpha-evaluation-dashboard`. Keep explicit results and configuration paths.

### Shared inference serving

The [Serving guide](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/serving/README.md) covers authentication, replica
admission, draining and controller recovery. Its [service mode](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/alphacore/serving/README.md#run-a-shared-pool-as-a-service)
describes per-host gateways. [qpool](qpool.md) covers pool status and local GPU
requests; GPU sampling and authenticated local request handling use the documented
Linux host facilities. In-process model calls use the generation contracts below.

## Foundation contracts

The [module map](module-layout.md) identifies current implementations and retained
compatibility imports. Use the implementation paths when developing new callers.

| Area | Guides | Implementation |
| --- | --- | --- |
| Generation | [Admission and transports](generation-boundary.md), [managed dispatch](generation-dispatch.md), [Hugging Face](huggingface-extraction.md) | [generation](../alphacore/generation) |
| Execution | [Tools and workspaces](execution-boundary.md), [concurrency and cancellation](execution-concurrency.md) | [execution](../alphacore/execution) |
| Processes | [Ownership records](process-records.md), [process-group settlement](process-group-settlement.md) | [process records](../alphacore/execution/process_records.py), [owned processes](../alphacore/execution/owned_process.py) |
| Containers | [Bounded Docker execution](container-runtime.md), [Podman loopback transport](podman-loopback-network.md) | [container runtime](../alphacore/execution/container_runtime), [sandboxes](../alphacore/execution/sandbox) |
| Memory | [Scopes, retention and shutdown](memory-boundary.md) | [memory](../alphacore/memory) |
| Environments | [Records, geometry and evidence](environment-contracts.md) | [environments](../alphacore/environments) |
| Storage | [Bounded reads and publication](storage-boundary.md) | [storage](../alphacore/storage), [artifacts](../alphacore/artifacts), [working directories](../alphacore/execution/working_directories) |
| Identity and access | [Manifest and independent approval](package-combinations.md#manifest-and-approval-boundary), [public interfaces](public-interfaces.md) | [package verification](../alphacore/security/package_verification.py), [workspace access](../alphacore/security/accounts_and_permissions.py) |

## Development and troubleshooting

Use [repository commands](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/repositories.md) and the [skills guide](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/SKILLS.md)
from the full checkout. Application checks run in their owning projects.
[Repeat the Quickstarts](getting-started.md#repeat-the-default-quickstarts) with
matching reviewed checkouts, manifest and original wheels.

| Symptom | Check |
| --- | --- |
| CLI or UI help works but an operation is unavailable | The selected provider, its API version and the application guide's prerequisites. |
| A wheel has the expected name but is refused | The selected manifest, archive hash, RECORD and independent consumer trust input. |
| A Podman workload cannot reach a host model | The explicit [loopback grant](podman-loopback-network.md) and target-host connectivity. |
| A worker disappears without a terminal result | The owning application's recovery contract and [process ownership records](process-records.md). |
| A public mechanism or schema changes | Affected foundation, packaged-resource and installed consumer checks. |

## Migration and rollback

Use the [current module map](module-layout.md) for Core imports and
[upgrade and rollback](migrations/upgrade-and-rollback.md) for replacing an
environment while preserving its state and artifact identities. Earlier
namespace migrations are indexed as [historical records](history/README.md);
their old source paths and candidate status do not describe current main.

## Releases and compatibility

Use the [current compatibility register](https://github.com/tmlr-group/AlphaCore/blob/main/docs/development/compatibility.md)
to discover combinations added after this documentation snapshot. This discovery
link follows main; it does not authorize installing an unreviewed artifact.
The [versioned compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md) records the combinations referenced by this snapshot.
Each entry names its platform, workload, exact artifacts and limits. Read the
corresponding [release instructions](https://github.com/tmlr-group/AlphaCore/tree/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/releases) before retrieving a bundle.
The default combination and separately approved upgrades may differ; follow the
named manifest and descriptor together. Approval of an offline combination does
not imply that a registry image or public release has been published.

## Validation and historical records

The [historical index](history/README.md) collects extraction reports, migration
snapshots, platform measurements and immutable receipts. They apply only to the
identities and environments they record. Historical passages retained inside a
current guide are labeled separately from its runtime contract.

## Source distribution documentation

The foundation source archive includes the current guides and module references
listed in `MANIFEST.in`. Repository-only application guides, development tools,
release inputs and historical records use online links pinned to an immutable
Core revision. Those links require repository access and describe that revision.
The current compatibility-register discovery link above is the explicit exception;
installation still requires a reviewed immutable manifest and its exact wheels.
Use a reviewed full checkout for publication, combination validation and developer
test commands. The foundation wheel contains its package resources, not this
documentation tree. Separate application wheels retain their own packaging.
