# Shared owned-process mechanisms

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
