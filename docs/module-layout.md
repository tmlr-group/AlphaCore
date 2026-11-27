# Module locations

AlphaCore groups shared mechanisms by the resource or data they handle. The CLI,
GUI, TUI and serving gateway each have their own project metadata and wheel.

| Location | Responsibility |
| --- | --- |
| `workspace_client/http_client.py` | Invoke Diana's workspace-scoped operations over HTTP. |
| `workspace_client/mcp_server.py` | Expose those operations through MCP stdio tools. |
| `execution/working_directories/` | Acquire and release task workspace leases, run local directory operations, snapshot and restore files. Local and container-backed workspaces use caller-owned references. |
| `execution/process_records.py` | Register captured process identities and clean up exact owned processes. |
| `execution/container_runtime/docker_program.py` | Run a bounded Python program in a fresh Docker container. |
| `security/accounts_and_permissions.py` | Manage accounts, workspace membership, sessions and scoped credentials. |
| `security/package_verification.py` | Measure loaded code and check installed-file ownership and consistency. Consumers supply their trusted identities. |
| `model_content/content_limits.py` | Bound model-visible blocks, inline images and projected content. |
| `model_content/answer_extraction.py` | Extract answer markers and remove text or LaTeX presentation wrappers. Applications interpret the extracted value. |
| `storage/files.py` | Bounded file reads, atomic publication and file leases. |
| `storage/hashing.py` | Compute file SHA-256 with optional cancellation checks. |
| `storage/sqlite_snapshot.py` | Coordinate bounded snapshots of caller-owned databases. |
| `http_targets/event_delivery.py` | Send events to configured HTTP targets and reconcile delivery receipts. |
| `http_targets/object_store.py` | Upload immutable objects to configured HTTP destinations. |
| `readonly_mapping.py` | Recursively freeze mappings and nested containers. |
| `stable_json.py` | Produce the existing stable JSON byte encoding for comparisons and digests. |
| `trace_encoding.py` | Encode OpenTelemetry spans and bounded batches. |

Generation profile checks live in `generation/profile_policy.py`. Provider endpoint,
model and credential grants live in `generation/provider_grants.py`. The OpenPI
client lives in `generation/vla/openpi_client.py`, alongside its connection
implementation. Memory adapters and lookup live in `memory/mem0_adapter.py`,
`memory/backend_registry.py` and `memory/lexical_search.py`.

Existing Python imports continue to resolve through compatibility modules. The
old and new module names share the implementation object, including existing
private helpers used by consumers. The old `execution.workspace` package and its
`lease` and `snapshot` submodules resolve to the working-directory implementation.
The `alphacore.storage` package exports the existing public file API and provides
`storage.files`, `storage.hashing` and `storage.sqlite_snapshot` for direct access.
The older `inference.huggingface` path continues to export the generation runtime.

Existing CLI commands continue to select their canonical implementation. The
workflow optimization entry point uses `alphacore_cli.workflow_optimization`,
measurement reports use `alphacore_cli.evaluation.measurement_report`, and the
optional object receiver uses `alphacore_gui.object_store_receiver`. Existing
module launches remain available through compatibility entry points.

```sh
python -m alphacore_gui.object_store_receiver --help
```

Tracing scope names, stored record schemas, workspace HTTP routes and installed
command names remain part of their existing compatibility contracts. Current
guides link to implementation locations. Historical receipts describe the paths
at the revisions they record.
