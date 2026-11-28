# Bounded container execution

`alphacore.execution.container_runtime.docker_program` owns the neutral Docker process mechanism. Callers pass
`ContainerProgramConfig` and `ContainerOwnership(namespace, label,
identity_schema)` explicitly. Benchmark truth, reward computation, candidate
selection, and source-workspace policy stay with the caller. No image is pulled
or built implicitly; `resolve_image` resolves an already-present image.

The runner retains the prior stdin-only JSON protocol, immutable image identity,
non-root user, read-only root, bounded noexec scratch, disabled network,
capability removal, seccomp and no-new-privileges checks, cgroup v2 CPU/memory/
swap/PID proof, bounded output, and owner-label cleanup on every exit. An
infrastructure or cleanup failure never becomes a candidate score.

Hebe preserves its existing `hebe-*` owner values,
`org.alphahebe.container-owner` label, and `alphahebe.container-python.v1` wire
schema through its owner adapter. Diana's migrated Circle Packing provider uses
the same contract because the submitted record already carries that owner.
The separate namespace runtime can reuse `FUNCTION_RUNNER_SOURCE`,
`OutputLimitError`, `exchange_bounded`, and `parse_json_value`; these implement
only bounded data transport, not an isolation guarantee.

## Actual LinuxKit acceptance

The original preflight required the interface list to equal `["lo"]`. Docker
Desktop's LinuxKit kernel also exposes dormant tunnel devices in an isolated
network namespace, causing a false rejection. The replacement proof requires
every non-loopback interface to be down and both IPv4 and IPv6 routing tables to
contain no non-loopback routes. Missing or malformed evidence fails closed.
Docker `NetworkMode=none`, capability removal, and all other restrictions remain
mandatory.

The following historical extraction check qualifies its recorded Docker
guest profile. Current combination selection remains in the
[compatibility register](https://github.com/tmlr-group/AlphaCore/blob/492e1b9e3d6f1da95bfa5d415049993d97d157fc/docs/development/compatibility.md).

<details>
<summary>Original LinuxKit acceptance</summary>

On the task Mac's Docker Desktop Linux kernel, 52 focused cases passed, including
real cgroup/isolation preflight, successful JSON output, wall timeout, output
overflow, memory exhaustion, and absence of remaining owned containers. The
existing task-owned immutable image was used without host mounts or image pulls.
Evidence label: `p6-real-docker-offline-proof`. These checks establish the Docker
Linux guest behavior; they do not establish native Darwin or Podman guarantees.

</details>

Run the live test from the full checkout with `ALPHACORE_TEST_CONTAINER_IMAGE` set to an existing
`sha256:` image ID, plus explicit `ALPHACORE_TEST_DOCKER` and
`ALPHACORE_TEST_DOCKER_HOST` when needed. Ordinary unit runs report an explicit
skip when the image is not provided. `alphacore.stable_json.canonical_json_bytes`
preserves the existing sorted, compact, ASCII-escaped, finite JSON encoding.
