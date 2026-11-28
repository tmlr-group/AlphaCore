# Shared owned-process mechanisms

`alphacore.execution.process_records` records exact PID/creation-time identities
in a caller-owned private directory. Callers supply the record schema and cleanup
authority. Process names and executable paths do not establish ownership.
Install `alphacore[process]` for its optional `psutil` dependency.

Use `control_directory` to validate the registry, `register_process` before
untrusted work starts, and `cleanup_processes` for recorded identities. Cleanup
refuses the controller and its ancestors. A changed creation time does not
authorize signaling a reused PID. Failed cleanup retains the record for retry.
The optional `error_type` preserves the caller's public exception type.

Records do not provide a sandbox. For a newly created subprocess session and
sole-reaper ownership, use [process-group settlement](process-group-settlement.md).
Applications retain their separate recovery, resource and isolation policy.

## Historical acceptance

<details>
<summary>Original process extraction checks</summary>

The first process extraction preserves the existing Diana/Hebe registry and
cleanup behavior. Records remain owner-specific wire formats: callers supply
their schema explicitly. The optional `error_type` argument preserves existing
public exception types; it is not a policy selection hook. `psutil` remains an
optional runtime dependency and is included in the development environment.

The host mechanism suite passed 18 tests on macOS ARM64, including actual
process termination, cleanup of a detached child after its owner receives
SIGKILL, stale PID/creation-time refusal, protected controller refusal, uncertain
cleanup record retention, private directory checks and hostile record files.
These results do not establish Seatbelt or Linux namespace enforcement.
Consumer and Linux validation are separate acceptance checks.

</details>
