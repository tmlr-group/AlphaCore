# Workspace MCP presentation

`WorkspaceClient` discovers operations from `/api/research/operations`. The service
owns operation permissions, descriptions and side effects. Core presents that
metadata through MCP and forwards admitted calls to the same HTTP authority.

Each operation supplies `name`, `permitted`, `input_schema`, `description` and an
`annotations` object containing four explicit booleans.

| Annotation | Meaning |
| --- | --- |
| `readOnlyHint` | The operation reads without changing workspace state. |
| `destructiveHint` | The operation can destroy existing data or state. |
| `idempotentHint` | Repeating the same request preserves the operation's outcome. |
| `openWorldHint` | The operation can interact with external systems. |

The default MCP tool list contains permitted operations with `readOnlyHint=true`.
An explicit `operations` selection may include permitted mutations. Each tool call
refreshes service capabilities, so credential revocation takes effect after a tool
was listed. The service also enforces permission checks when executing the call.

Services must provide these annotations before using this MCP adapter. Missing or
ambiguous hints produce a capability error. Core's regular HTTP client can still
read capability documents and execute their permitted operations independently.
Upgrade the Diana capability producer together with the Core MCP consumer. The
CLI supplies its application server name; the shared adapter accepts a
`server_name` argument.

## Trace service identity

`alphacore.trace_encoding.envelope(spans, service_name="application.name")` encodes
an application's spans with its explicit OpenTelemetry service name. Diana passes
`diana.native` at both size-admission and publication boundaries. The shared
encoder requires `service_name`. The historical `alphacore.observability` adapter
supplies its original default for existing callers. The instrumentation scope and
batch encoding preserve saved data.
