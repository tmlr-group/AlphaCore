# Canonical-only clients and shared execution mechanisms

The coordinated release removes historical provider-module lookup from Core's
clients. It does not change wire API versions, command arguments, request
schemas, file migration receipts, or training admission rules. Install the
client and provider wheels from the same approved offline combination.

## Release boundary

- `alphacore` 0.1.1 adds generic execution mechanisms without depending on a
  product package.
- `alphacore-cli` and `alphacore-gui` 0.2.0 require the new canonical module
  layout for selected operations.
- Optional provider extras declare Apollo `>=4.0.0.dev0,<5`, Diana `>=0.2,<0.3`,
  and Hebe `>=0.2,<0.3`. Base client imports and help remain provider-free.
- An absent canonical module, absent provider dependency, incompatible API
  version, or missing operation is an error. Old modules are never tried.
- Historical module names in old documentation or serialized Python objects
  are not supported import aliases in this release. JSON wire identities and
  explicit offline state migration are separate contracts and remain intact.

CLI 0.2.3 and GUI 0.2.5 additionally admit the stable Apollo 0.3.0 release.
Their Apollo extra uses `>=0.3.0,<5.0.0.dev0`: naming the prerelease upper
boundary preserves eligibility of historical 3.x/4.x development wheels while
excluding the 5.x series. Public API checks and canonical imports are unchanged.

## Client ownership map

| Operation | Required owner |
| --- | --- |
| Apollo workbench and verified state copy | `alphaapollo.task_service.api` and `.migrate` |
| Apollo Bio and robotics serving | `alphaapollo.domains.bio` and `.robotics` serving APIs |
| Diana dashboard | `alphadiana.evaluation_service.api` |
| Diana campaign and single rollout | `alphadiana.workflows.campaign_api` and `.single_rollout` |
| Hebe training, optimization, replay, runs and configuration resources | `alphahebe.api` |

Core owns parsing and presentation. Provider callables receive the original
configuration object and explicit arguments. The selected provider retains
scientific policy, resource budgets, workflow composition, and authorization.

The removed `alphacore_gui._provider_import` helper has no replacement alias.
Serving, evaluation, improvement, and state-migration loaders import their
canonical provider directly.

## Generic extraction from Diana

| Previous implementation | Canonical mechanism | Policy retained in Diana |
| --- | --- | --- |
| `engine/container_runtime/podman_cli.py` | `alphacore.execution.container_runtime.podman_cli` | Workload commands, owned labels, requested budgets |
| `engine/container_runtime/gpu.py` | `alphacore.execution.container_runtime.gpu` | Device authorization and selection |
| `engine/container_runtime/ports.py` | `alphacore.execution.container_runtime.ports` | Which ports may be published |
| `engine/container_runtime/proxy_env.py` | `alphacore.execution.container_runtime.proxy_env` | Source environment selection |
| `engine/container_runtime/podman_socket.py` | `alphacore.execution.container_runtime.podman_socket` | Product environment-variable policy |
| `engine/sandbox/local.py` execution and workspace operations | `alphacore.execution.working_directories.local_directory.LocalWorkspace` | Sandbox registration, typed evaluation results, configured working directory |

`LocalWorkspace` is local process and file management, not a security sandbox.
It preserves shell-free argv execution, checked relative upload/download paths,
caller-owned directory retention, and cleanup of its own temporary directory.
The caller selects its temporary-directory prefix and adapts the generic result
to its own record type.

The extracted Podman class is an imperative container-management port. Existing
`alphacore.execution.sandbox._podman` functions serve a different sandbox
execution and streaming contract; their signatures and lifecycle semantics
were not conflated during this extraction.

## Validation and limits

Focused execution checks passed on Python 3.10 and 3.13: 17 tests per version.
They cover real small local child processes, nonzero exit/output, working
directories, argv shell rejection, traversal/symlink refusal, caller-owned
files, owned temporary cleanup, container argv/timeouts/secret redaction,
mandatory ownership filters, and generic GPU/port/proxy/socket transformations.
Container commands use injected runners; no containers or GPUs were started.

Preliminary client source tests passed on Python 3.10 and 3.13: 183 tests per
version, using the preceding installed provider combination. Subprocesses that
use isolated Python still see those preceding installed clients. These results
are not qualification of the new coordinated wheel combination. Final installed
client/provider validation must use the newly built six-wheel candidate.

The evaluation OpenAPI fixture was captured from the previously accepted Diana
`bb44beb6efb9ba8653c64482f692f96667b1fbae` wheel. It preserves the existing route
contract after removal of historical dashboard Python modules. The test compares
every recorded path and the full component schema with the current Core app.

Linux/NVIDIA, real model, container, and training validation remain separate
and deferred under the user's existing scope limits.

## Qualified offline delivery

The bounded Mac structural qualification and exact wheel identities are now recorded in
[the canonical-only delivery report](../validation/2026-11-05-canonical-only-mac.md).
All four offline consumers and 77 distribution-metadata checks passed. Original
issues remain open for the explicit owner-deferred acceptance listed in that report.
