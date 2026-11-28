# Optional tool and sandbox mechanisms

`alphacore.execution` owns immutable invocation/response records, strict tool
schema validation, bounded output capture, process-group cleanup, validated
sandbox descriptors and lifecycle tracking, and local/Docker/Podman transports.
Install the `execution` extra for record validation, or `docker` for the optional
Docker SDK. Importing the Core foundation does not import these extras.

The catalog constructor requires explicit tool specifications. Lifecycle
management requires an explicit default profile. Neither registers an
application's tools, chooses an image, grants an actor access or selects a
workflow. Apollo retains its catalog descriptions, named profiles, grants,
approved-Python admission and manager composition. Historic descriptor defaults,
wire values, provenance markers and temporary-path prefixes remain compatible.

Artifact persistence is a structural caller-owned `ArtifactWriter` port. Core
only requests `put`, `put_file` and `ref`; it does not choose a run directory, archive
format or retention policy. Stream limits, full durable output, cancellation,
resource-limit refusal and process-group ownership retain their prior semantics.
On macOS the local backend still reports unenforceable address-space limits and
refuses per-sandbox process caps. Host subprocesses are not container isolation.

## Artifacts, tools and workspaces

Core owns `ArtifactStore`, `InMemoryArtifactStore`, Bash execution and the
workspace file worker. Callers supply store roots, sandbox profiles and tool
selection. Python preimports and final-expression presentation remain application
policy.

Public HTTP and PDF worker mechanisms and bounded model-media validation also
live in Core. The optional `mcp` extra registers explicitly supplied tools and
uses a mandatory application result-projector callback. It does not choose tool
catalogs, observation budgets or recovery guidance. The `pdf` extra supplies the
document parser. Search providers, credentials, catalogs and feedback policy
remain with the application. Existing public-address pinning, redirect checks,
worker deadlines, media size limits and queued-request cancellation are retained.

Workspace leases and snapshot/restore live in `execution.working_directories`
and use only the standard library. The caller supplies workspace and snapshot
roots, retention and verification policy.

Restore checks the bounded reference and extracts into private staging before
changing the live workspace. Replacement preserves the workspace root inode and
requires exclusive caller access throughout restore. Private staging and backup
directories live inside the workspace, so mounts need no parent write access or
cross-filesystem moves. A failed replacement rolls back its moves;
if rollback also fails, the error identifies the retained recovery directory.
Disk snapshots retain the existing `<ref>.tar` layout without retaining every
archive in memory. Workspace and snapshot-store roots must not overlap.

Artifact and snapshot publication share the standard-library `storage.publish_content`
primitive. It publishes completed staging files without replacement. Fresh
publications do not reread their bytes; an occupied address is checked before reuse.

## VLA transport

Neutral VLA protocols/results and the MessagePack/WebSocket connection now have
a Core owner. `BoundedOpenPIClient` requires caller-supplied expected-identity and
server-metadata validators plus an explicit client identity. It provides the
existing readiness/handshake/inference deadlines, no-retry behavior, late-client
cleanup and idempotent close. Apollo retains accepted OpenPI revisions, benchmark
adapters and required JAX-GPU provenance policy. The official OpenPI client is a
caller-provisioned optional dependency; no model runtime is installed by Core.

## Historical acceptance

The records below describe successive extraction candidates. Select release
evidence through the [compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md);
these counts do not qualify another wheel or runtime profile.

<details>
<summary>Original extraction checks and frozen-wheel observations</summary>

Provider tests retain historical catalog/profile values as explicit test data.
They cover schema rejection, UTF-8 output, lifecycle identity, container command
construction and real local kernel limits/descendant cleanup. Container command
tests use a scripted transport; real Docker/Podman image execution is a separate
platform gate. File/shell tool composition, MCP presentation, HTTP/PDF mechanisms
and application policy are subsequent slices.

Initial Mac arm64 validation passed 130 provider cases plus 14 native backend
cases, including real child/descendant termination and resource-limit behavior.
Evidence labels are `p6-tools-sandbox-provider313-verified` and
`p6-native-backend-provider313`. Installed-only verification and application
consumer compatibility are recorded separately after the wheel freeze.

The frozen `f60d330e` wheel then passed all 144 provider cases in an independent
Python 3.13 installation with only Core, Pydantic and pytest. RECORD validation
and measured origins confirmed that Apollo, Diana, Hebe, Torch, Ray, verl,
OpenAI, MCP and the Docker SDK were absent. Evidence is
`p6-tools-independent-origin313`, `p6-tools-independent-provider313`, and the
external measured record `tools-wheel-f60d330e.json`. Optional Docker SDK/image
execution is not claimed by the daemon-free transport tests.

The next bounded slice owns the existing content-addressed `ArtifactStore` and
`InMemoryArtifactStore`, Bash execution and workspace file worker. Store roots,
sandbox profiles and tool selection remain explicit caller inputs. Existing
byte digests, artifact flags, symlink/path checks, output caps and process cleanup
are preserved. The Python compatibility adapter's preimports and final-expression
printing remain Apollo policy. All 52 Bash, workspace, output accumulator and CAS
provider cases passed in the independent Core-only Python 3.13 profile
(`p6-file-cas-provider313`); frozen installed verification follows separately.

The frozen `7d0d53b2` wheel then passed the same 52 cases under `python -I` with
verified RECORD and installed origins, without any Alpha application or training
provider installed (`p6-file-cas-independent-provider313`,
`file-cas-wheel-7d0d53b2.json`).

Public HTTP and PDF worker mechanisms and bounded model-media validation also
live in Core. The optional `mcp` extra registers explicitly supplied tools and
uses a mandatory application result-projector callback. It does not choose tool
catalogs, observation budgets or recovery guidance. The `pdf` extra supplies the
document parser. Search providers, credentials, catalogs and feedback policy
remain with the application. Existing public-address pinning, redirect checks,
worker deadlines, media size limits and queued-request cancellation are retained.
All 55 transport/media cases passed with actual loopback proxy and in-memory MCP
sessions plus constructed PDFs (`p6-web-mcp-provider313`).

Frozen HTTP/PDF/MCP wheel `845099c0` also passed all 55 cases under `python -I`.
Its RECORD and measured origins were verified with no Alpha applications or
training providers installed (`p6-web-mcp-independent-provider313`,
`web-mcp-wheel-845099c0.json`).

Workspace leases and deterministic snapshot/restore are standard-library-only
Core mechanisms. Callers supply the workspace and snapshot-store roots; Core
does not select run retention or a verifier policy. The existing tar/git
round-trip, symlink validation, Python 3.10 fallback and retryable lease release
tests passed all 21 cases (`p6-workspace-provider313`).

Frozen workspace wheel `72a37695` passed the same 21 cases with installed-only
imports (`p6-workspace-independent-provider313`).

Neutral VLA protocols/results and the MessagePack/WebSocket connection now have
a Core owner. `BoundedOpenPIClient` requires caller-supplied expected-identity and
server-metadata validators plus an explicit client identity. It provides the
existing readiness/handshake/inference deadlines, no-retry behavior, late-client
cleanup and idempotent close. Apollo retains accepted OpenPI revisions, benchmark
adapters and required JAX-GPU provenance policy. The official OpenPI client is a
caller-provisioned optional dependency; no model runtime is installed by Core.
Ten source provider cases passed with real loopback readiness and controlled
connection replies (`p6-vla-transport-provider313`).

</details>

## Related runtime contracts

[Concurrency and cancellation](execution-concurrency.md),
[generation dispatch](generation-dispatch.md),
[process records](process-records.md) and
[process-group settlement](process-group-settlement.md) describe resource ownership,
admission, cancellation and cleanup.
