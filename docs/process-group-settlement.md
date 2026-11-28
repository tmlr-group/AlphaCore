# Owned process settlement

`alphacore.execution.owned_process.run_process_group` starts one child in a new
session and retains sole ownership until its process group is settled. It
accepts inherited or file-backed streams, an optional PID-recording callback,
and finite operation, termination-grace and cleanup bounds. It returns a
`subprocess.CompletedProcess` without captured output.

`alphacore.execution.owned_process.run_process_group` accepts an optional
`cancelled` callback. Cancellation raises `InterruptedError` after the owned
process group has been settled. Consumers requiring cancellation check
`PROCESS_GROUP_API_VERSION >= 2`. Consumers requesting whole-group TERM grace or
the `on_exit` callback check `PROCESS_GROUP_API_VERSION >= 3`. Existing calls
keep leader-only termination grace.

Exit observation does not reap the leader: Linux and supported macOS Python
versions use `waitid(WNOWAIT)`; macOS Python 3.10 uses `kqueue(NOTE_EXIT)`. A
normally exited leader skips termination grace by default. Timeout or callback
failure allows the configured leader-only TERM grace, followed by group KILL
before the final wait. After reaping, only read-only group-absence checks are
permitted.
The original failure is preserved when settlement succeeds. An unconfirmed
settlement raises `ProcessGroupCleanupError`, chaining the original failure.

`PROCESS_GROUP_API_VERSION >= 3` supports `terminate_group=True` and the optional
`on_exit` callback. The callback observes the leader's exit before settlement.
Timeout and cancellation paths skip it. An exception from the callback is
propagated after settlement, and the callback must leave reaping to the owner.
With a positive `terminate_grace`, `terminate_group=True` sends TERM to the
group even after observing leader exit so descendants can finish their cleanup.
Grace ends early if the group is absent or its remaining members are confirmed
zombies. An unavailable or inconclusive process inventory leaves the grace
deadline in effect. A zero grace goes directly to KILL. The final wait and
absence confirmation use the separate `cleanup_timeout`. The default
`terminate_group=False` keeps the version 2 behavior, including its cancellation
callback and return/exception contract.

Callers must not reap the child from the callback or another thread. Custom
SIGCHLD dispositions are rejected before spawning. Detached descendants and
external containers retain their separate cleanup owners. The API does not
promise recovery from forced termination of its own process.

## Historical acceptance

<details>
<summary>Version 2 process-group evidence</summary>

The version 2 source slice passed all 26 focused cases on macOS Python 3.10.22 and
3.13.18, including a one-shot interruption during termination grace. A separate
offline Linux arm64 container witness passed normal exit 0, nonzero exit 7,
timeout and callback-error cases with real acknowledged descendants; each
leader, descendant and group was absent afterward. The Linux image, inputs and
container inventory were unchanged. These checks qualify process ownership;
training, model quality and GPU acceptance remain separate.

Source SHA-256: `1c45789f72eb077ec015721f12da5f1fbb4bc1541ce09163c66e15a99a3aa25b`.
Focused-test SHA-256: `98dcee8e4f698cd10a885017cd0674d7c93d67990f07468c76c339b0036801a4`.
Linux witness receipt SHA-256: `7a2e7713a4fc51e88fa65fd83728ac14a5797b9db4c85c11c152ecf70a8b9154`.

</details>

## Observing exit without reaping

`alphacore.execution.owned_process.ChildExitObserver` observes an exclusively
owned, unreaped child on Linux and macOS. Create it before spawning when possible,
then attach the child PID with `attach(pid)`. `wait(timeout, args)` returns when
exit is observed and raises `subprocess.TimeoutExpired` when its bound expires.
A zero timeout provides a nonblocking probe. `close()` releases observer resources.

The caller owns group cleanup and the final process wait. Keep the leader unreaped
until the final group signal so its PID/PGID cannot be reused during cleanup. An
external reaper or an unexpected event produces an ownership/observer error.
The observer is shared infrastructure; each resource owner supplies its lifecycle.
