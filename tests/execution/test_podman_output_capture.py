"""Complete finite captures and fail-closed remote reads without Podman or sleeps."""

from __future__ import annotations

import subprocess

import pytest

from alphacore.execution.sandbox._podman import backend, runner
from alphacore.execution.sandbox.base import CancellationToken, SandboxProfile


class _Transport:
    """Model remote files and elapsed IPC time, not the accumulator/drain code."""

    def __init__(self):
        self.files = {"stdout": b"x" * (2 * 1024 * 1024) + b"\nactual-tail\n", "stderr": b""}
        self.clock = 0.0
        self.latency = 0.081
        self.snapshot = None
        self.snapshot_error = None
        self.read_error = None
        self.grow = False
        self.live_polls = 0
        self.cancel_at = None
        self.token = CancellationToken()
        self.commands = []
        self.reads = []
        self.timeouts = []
        self.signals = []
        self.snapshots = 0
        self.accumulators = []

    def popen(self, argv, **kwargs):
        owner = self
        assert kwargs["start_new_session"] is True
        self.commands.append(list(argv))
        fault = (
            self.snapshot_error
            if "alphaapollo-output-sizes" in argv
            else self.read_error
            if "alphaapollo-read" in argv
            else None
        )
        if fault == "spawn_oserror":
            raise OSError(24, "remote reader could not be spawned")

        class Process:
            pid = 999999
            returncode = 0

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def poll(self):
                if "alphaapollo-bash" in argv and owner.live_polls:
                    owner.live_polls -= 1
                    return None
                return self.returncode

            def wait(self, timeout=None):
                return self.returncode

            def communicate(self, timeout=None):
                owner.timeouts.append(timeout)
                owner.clock += owner.latency
                if "alphaapollo-output-sizes" in argv:
                    owner.snapshots += 1
                    error = owner.snapshot_error
                    data = owner.snapshot
                    if data is None:
                        data = (
                            f"{len(owner.files['stdout'])}\n{len(owner.files['stderr'])}\n".encode()
                        )
                    if owner.cancel_at == "snapshot":
                        owner.token.cancel()
                else:
                    marker = argv.index("alphaapollo-read")
                    # Accept both the historical fixed count and the new bounded
                    # count so old-runtime regression failures reach the oracle.
                    args = argv[marker + 1 :]
                    stream = "stdout" if args[0].endswith(".stdout") else "stderr"
                    offset = int(args[1]) - 1
                    count = int(args[2]) if len(args) == 3 else 32768
                    owner.reads.append((stream, offset, count))
                    data = owner.files[stream][offset : offset + count]
                    error = owner.read_error if stream == "stdout" else None
                    if owner.grow and stream == "stdout":
                        owner.files[stream] += b"background\n" * 10000
                    if owner.cancel_at == "read" and stream == "stdout":
                        owner.token.cancel()
                if error == "timeout":
                    raise subprocess.TimeoutExpired(argv, timeout)
                if error == "communicate_oserror":
                    raise OSError(5, "remote reader transport failed")
                if error == "nonzero":
                    self.returncode = 125
                    return b"", b"remote read failed"
                if error == "short":
                    return data[:-1], b""
                return data, b""

        return Process()

    def run(self):
        return runner._streaming_podman_exec(
            "owned-fixture",
            "finite immutable producer",
            timeout_seconds=30,
            on_output=None,
            cancellation=self.token,
        )


@pytest.fixture
def transport(monkeypatch):
    state = _Transport()
    original = runner.OutputAccumulator

    def accumulator(**kwargs):
        value = original(**kwargs)
        state.accumulators.append(value)
        return value

    monkeypatch.setattr(runner, "OutputAccumulator", accumulator)
    monkeypatch.setattr(runner.subprocess, "Popen", state.popen)
    monkeypatch.setattr(runner.time, "monotonic", lambda: state.clock)
    monkeypatch.setattr(runner.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        runner, "signal_process_group", lambda process, signal: state.signals.append(signal)
    )
    monkeypatch.setattr(
        runner, "default_runner", lambda *args, **kwargs: runner.PodmanResult("", "", 0)
    )
    try:
        yield state
    finally:
        for accumulator in state.accumulators:
            accumulator.discard()


def test_finite_multimegabyte_capture_preserves_every_byte_and_tail(transport):
    expected = transport.files["stdout"]
    result = transport.run()
    assert result.exit_code == 0 and not result.timed_out and not result.cancelled
    assert result.stdout_capture_path.read_bytes() == expected
    assert len(expected) == 2 * 1024 * 1024 + len(b"\nactual-tail\n")
    assert result.stdout == "actual-tail\n"
    assert result.stdout_truncation.total_bytes == len(expected)
    assert transport.clock < 10
    assert transport.snapshots == 1
    assert len(transport.reads) == 65
    assert all(stream == "stdout" for stream, _, _ in transport.reads)


def test_background_growth_does_not_extend_frozen_capture(transport):
    transport.files["stdout"] = b"original\n" * 8000
    expected = transport.files["stdout"]
    transport.grow = True
    result = transport.run()
    assert result.exit_code == 0
    assert result.stdout_capture_path.read_bytes() == expected
    assert len(transport.files["stdout"]) > len(expected)
    assert transport.snapshots == 1 and len(transport.reads) == 3


def test_global_drain_deadline_refuses_partial_success(transport):
    transport.latency = 0.25
    with pytest.raises(runner.PodmanCliError, match="deadline"):
        transport.run()
    assert 10 <= transport.clock <= 10.25
    assert all(0 < value <= 2 for value in transport.timeouts)
    assert all(not value.capture_path.exists() for value in transport.accumulators)


@pytest.mark.parametrize("snapshot", [b"", b"1", b"1 2 3", b"-1 0", b"1.0 0", b"bad 0"])
def test_malformed_snapshot_refuses_without_publishing_capture(transport, snapshot):
    transport.snapshot = snapshot
    with pytest.raises(runner.PodmanCliError, match="size snapshot"):
        transport.run()
    assert not transport.reads
    assert all(not value.capture_path.exists() for value in transport.accumulators)


@pytest.mark.parametrize("error", ["nonzero", "timeout"])
def test_failed_snapshot_refuses_without_publishing_capture(transport, error):
    transport.snapshot_error = error
    with pytest.raises(runner.PodmanCliError, match="output read"):
        transport.run()
    assert not transport.reads
    assert bool(transport.signals) == (error == "timeout")
    assert all(not value.capture_path.exists() for value in transport.accumulators)


@pytest.mark.parametrize("error", ["short", "nonzero", "timeout"])
def test_failed_finite_read_refuses_without_publishing_capture(transport, error):
    transport.read_error = error
    with pytest.raises(runner.PodmanCliError, match="output"):
        transport.run()
    assert transport.reads
    assert all(not value.capture_path.exists() for value in transport.accumulators)


def test_snapshot_cannot_shrink_below_already_observed_bytes(transport):
    transport.live_polls = 1
    transport.snapshot = b"0 0"
    with pytest.raises(runner.PodmanCliError, match="shrank"):
        transport.run()
    assert transport.reads[0] == ("stdout", 0, 32768)
    assert all(not value.capture_path.exists() for value in transport.accumulators)


@pytest.mark.parametrize("stage", ["snapshot", "read"])
@pytest.mark.parametrize("fault", ["spawn_oserror", "communicate_oserror"])
def test_reader_oserror_uses_capture_failure_boundary(transport, stage, fault):
    setattr(transport, stage + "_error", fault)
    with pytest.raises(runner.PodmanCliError, match="output"):
        transport.run()
    assert all(not value.capture_path.exists() for value in transport.accumulators)


@pytest.mark.parametrize("when", ["before_snapshot", "snapshot", "read"])
def test_post_exit_cancellation_is_not_reported_as_success(transport, when):
    transport.cancel_at = when
    if when == "before_snapshot":
        transport.token.cancel()
    result = transport.run()
    assert result.exit_code == 130 and result.cancelled and not result.timed_out
    assert result.stdout_capture_path.stat().st_size < len(transport.files["stdout"])
    if when == "before_snapshot":
        assert not transport.snapshots and not transport.reads


@pytest.mark.parametrize("kill_outcome", ["success", "nonzero", "raises"])
def test_capture_failure_poisoning_and_owned_cleanup_prevent_reuse(monkeypatch, kill_outcome):
    calls = []
    killed = []
    # The fallback keeps the negative oracle meaningful on the old wheel: it
    # returns a generic failure but neither poisons nor kills the owned sandbox.
    error_type = getattr(runner, "PodmanOutputError", runner.PodmanCliError)

    def fail(*args, **kwargs):
        calls.append(args)
        raise error_type("remote capture failed")

    def kill(name, **kwargs):
        killed.append(name)
        if kill_outcome == "raises":
            raise RuntimeError("owned cleanup failed")
        return runner.PodmanResult("", "", 125 if kill_outcome == "nonzero" else 0)

    monkeypatch.setattr(backend, "exec_in_streaming", fail)
    monkeypatch.setattr(backend, "kill_container", kill)
    instance = backend.PodmanBackend(
        profile=SandboxProfile(name="fixture", kind="podman", image="fixture"),
        instance_id="capture-fixture",
        runner=lambda *args, **kwargs: runner.PodmanResult("", "", 0),
    )
    try:
        first = instance.exec_stream("first")
        second = instance.exec_stream("must not dispatch")
        assert first.exit_code == second.exit_code == -1
        assert first.artifacts == second.artifacts == []
        assert "capture failed" in first.stderr
        assert "unavailable" in second.stderr
        assert len(calls) == 1
        assert killed == ["apollo_pod_capture-fixture"]
    finally:
        instance.release()
