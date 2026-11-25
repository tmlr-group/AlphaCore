"""Owned waiting must keep the leader unreaped until the final group signal."""

import errno
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from alphacore.execution import owned_process


def _gone(group):
    with pytest.raises(ProcessLookupError):
        os.killpg(group, 0)


def _family(tmp_path, outcome, *, leader_ignores_term=False):
    """A real acknowledged TERM-resistant child; a bounded lifetime aids cleanup."""
    state = tmp_path / "child.json"
    child = (
        "import json,os,pathlib,signal,sys,time;"
        "signal.signal(signal.SIGTERM,signal.SIG_IGN);"
        "p=pathlib.Path(sys.argv[1]);t=p.with_suffix('.tmp');"
        "t.write_text(json.dumps({'pid':os.getpid(),'group':os.getpgrp()}));t.replace(p);"
        "time.sleep(8)"
    )
    script = tmp_path / "leader.py"
    script.write_text(
        "import pathlib,signal,subprocess,sys,time\n"
        + ("signal.signal(signal.SIGTERM,signal.SIG_IGN)\n" if leader_ignores_term else "")
        + f"state=pathlib.Path({str(state)!r})\n"
        f"child=subprocess.Popen([sys.executable,'-c',{child!r},str(state)])\n"
        "deadline=time.monotonic()+3\n"
        "while not state.exists():\n"
        " if time.monotonic()>deadline: raise RuntimeError('child did not acknowledge')\n"
        " time.sleep(.005)\n"
        + (f"raise SystemExit({outcome})\n" if isinstance(outcome, int) else "time.sleep(8)\n")
    )
    return [sys.executable, str(script)], state


@pytest.mark.parametrize("returncode", [0, 7])
def test_normal_exit_preserves_code_and_removes_acknowledged_descendant(tmp_path, returncode):
    argv, state = _family(tmp_path, returncode)
    with (tmp_path / "worker.log").open("w") as log:
        result = owned_process.run_process_group(
            argv,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=3,
            cleanup_timeout=3,
        )
    assert result.args == argv and result.returncode == returncode
    assert result.stdout is result.stderr is None
    _gone(json.loads(state.read_text())["group"])


@pytest.mark.parametrize("failure", ["timeout", "callback", "interrupt"])
def test_failures_preserve_original_error_after_group_cleanup(tmp_path, failure):
    argv, state = _family(tmp_path, "running")
    error = (
        OSError("recording process metadata failed")
        if failure == "callback"
        else KeyboardInterrupt()
    )
    spawned = []

    def on_spawn(pid):
        spawned.append(pid)
        deadline = time.monotonic() + 3
        while not state.exists():
            assert time.monotonic() < deadline
            time.sleep(0.005)
        if failure != "timeout":
            raise error

    expected = subprocess.TimeoutExpired if failure == "timeout" else type(error)
    with pytest.raises(expected) as caught:
        owned_process.run_process_group(
            argv,
            timeout=0.02,
            terminate_grace=0.05,
            cleanup_timeout=3,
            on_spawn=on_spawn,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    if failure != "timeout":
        assert caught.value is error
    assert json.loads(state.read_text())["group"] == spawned[0]
    _gone(spawned[0])


def test_no_reaping_poll_or_signal_after_final_wait(monkeypatch, tmp_path):
    real_popen, real_kill, real_killpg = subprocess.Popen, os.kill, os.killpg
    reaped = []
    signals = []

    class Process(real_popen):
        def poll(self):
            pytest.fail("No poll/send_signal/terminate/kill may reap the owned leader")

        def wait(self, timeout=None):
            result = super().wait(timeout)
            reaped.append(self.pid)
            return result

    def kill(pid, sig):
        assert pid not in reaped
        signals.append((pid, sig))
        return real_kill(pid, sig)

    def killpg(group, sig):
        assert sig == 0 or group not in reaped
        signals.append((group, sig))
        return real_killpg(group, sig)

    monkeypatch.setattr(owned_process.subprocess, "Popen", Process)
    monkeypatch.setattr(owned_process.os, "kill", kill)
    monkeypatch.setattr(owned_process.os, "killpg", killpg)
    argv, _ = _family(tmp_path, 7)
    result = owned_process.run_process_group(argv, timeout=3, cleanup_timeout=3)
    assert result.returncode == 7 and len(reaped) == 1
    assert any(sig == signal.SIGKILL for _, sig in signals)
    assert signals[-1][1] == 0


def test_actual_already_exited_leader_keeps_original_status(monkeypatch):
    real_popen = subprocess.Popen

    class AlreadyExited(real_popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            time.sleep(0.1)  # Deliberately do not poll or wait before observer registration.

    monkeypatch.setattr(owned_process.subprocess, "Popen", AlreadyExited)
    assert (
        owned_process.run_process_group(
            [sys.executable, "-c", "raise SystemExit(7)"],
            timeout=3,
            cleanup_timeout=3,
        ).returncode
        == 7
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="Darwin kqueue fallback contract")
def test_actual_kqueue_fallback_handles_already_exited_leader(monkeypatch):
    monkeypatch.setattr(owned_process.os, "waitid", None, raising=False)
    test_actual_already_exited_leader_keeps_original_status(monkeypatch)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout": -1},
        {"timeout": float("inf")},
        {"timeout": float("nan")},
        {"timeout": True},
        {"terminate_grace": -1},
        {"terminate_grace": float("nan")},
        {"cleanup_timeout": 0},
        {"cleanup_timeout": float("inf")},
        {"stdin": subprocess.PIPE},
        {"stdout": subprocess.PIPE},
        {"stderr": subprocess.PIPE},
        {"on_spawn": 1},
    ],
)
def test_invalid_arguments_refuse_before_spawn(monkeypatch, kwargs):
    monkeypatch.setattr(
        owned_process.subprocess, "Popen", lambda *a, **k: pytest.fail("No allocation")
    )
    with pytest.raises(ValueError):
        owned_process.run_process_group([sys.executable, "-c", "pass"], **kwargs)


@pytest.mark.parametrize("handler", [signal.SIG_IGN, lambda *args: None])
def test_nondefault_sigchld_refuses_before_spawn(monkeypatch, handler):
    monkeypatch.setattr(owned_process.signal, "getsignal", lambda sig: handler)
    monkeypatch.setattr(
        owned_process.subprocess, "Popen", lambda *a, **k: pytest.fail("No allocation")
    )
    with pytest.raises(ValueError, match="SIGCHLD"):
        owned_process.run_process_group([sys.executable, "-c", "pass"])


def test_unconfirmed_group_is_cleanup_failure_not_success(monkeypatch):
    real_killpg = os.killpg
    real_popen = subprocess.Popen
    process = None

    def spawn(*args, **kwargs):
        nonlocal process
        process = real_popen(*args, **kwargs)
        return process

    def killpg(group, sig):
        if sig == 0:
            raise PermissionError(errno.EPERM, "group absence unknown")
        return real_killpg(group, sig)

    monkeypatch.setattr(owned_process.subprocess, "Popen", spawn)
    monkeypatch.setattr(owned_process.os, "killpg", killpg)
    with pytest.raises(owned_process.ProcessGroupCleanupError):
        owned_process.run_process_group(
            [sys.executable, "-c", "pass"],
            timeout=3,
            cleanup_timeout=0.02,
        )
    assert process is not None and process.returncode == 0


def test_cleanup_failure_chains_original_callback_error(monkeypatch):
    real_settle = owned_process._settle
    original = OSError("metadata unavailable")

    def fail_after_settlement(*args):
        real_settle(*args)
        raise RuntimeError("cleanup confirmation failed")

    def callback(pid):
        raise original

    monkeypatch.setattr(owned_process, "_settle", fail_after_settlement)
    with pytest.raises(owned_process.ProcessGroupCleanupError) as caught:
        owned_process.run_process_group(
            [sys.executable, "-c", "import time;time.sleep(8)"],
            on_spawn=callback,
            cleanup_timeout=3,
        )
    assert caught.value.__cause__ is original


def test_interrupt_during_term_still_kills_and_reaps_owned_group(monkeypatch, tmp_path):
    argv, state = _family(tmp_path, "running")
    calls = []

    def interrupted_term(pid, sig):
        calls.append((pid, sig))
        assert sig == signal.SIGTERM
        raise KeyboardInterrupt("interrupt during termination")

    def acknowledged(pid):
        deadline = time.monotonic() + 3
        while not state.exists():
            assert time.monotonic() < deadline
            time.sleep(0.005)

    monkeypatch.setattr(owned_process.os, "kill", interrupted_term)
    with pytest.raises(owned_process.ProcessGroupCleanupError) as caught:
        owned_process.run_process_group(
            argv,
            timeout=0.02,
            terminate_grace=0.02,
            cleanup_timeout=3,
            on_spawn=acknowledged,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    assert isinstance(caught.value.__cause__, subprocess.TimeoutExpired)
    assert calls == [(json.loads(state.read_text())["group"], signal.SIGTERM)]
    _gone(calls[0][0])


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="POSIX one-shot timer contract")
def test_one_shot_alarm_during_leader_grace_still_settles_group(monkeypatch, tmp_path):
    argv, state = _family(tmp_path, "running", leader_ignores_term=True)
    real_kill = os.kill
    alarms = []
    previous_handler = signal.getsignal(signal.SIGALRM)
    previous_timer = signal.getitimer(signal.ITIMER_REAL)
    assert previous_timer == (0.0, 0.0), "This owned test requires an idle alarm timer"

    def alarm(signum, frame):
        alarms.append(signum)
        raise TimeoutError("one-shot interruption during leader grace")

    def term_then_alarm(pid, sig):
        real_kill(pid, sig)
        assert sig == signal.SIGTERM
        signal.setitimer(signal.ITIMER_REAL, 0.02)

    def acknowledged(pid):
        deadline = time.monotonic() + 3
        while not state.exists():
            assert time.monotonic() < deadline
            time.sleep(0.005)

    monkeypatch.setattr(owned_process.os, "kill", term_then_alarm)
    signal.signal(signal.SIGALRM, alarm)
    try:
        with pytest.raises(owned_process.ProcessGroupCleanupError) as caught:
            owned_process.run_process_group(
                argv,
                timeout=0.02,
                terminate_grace=0.5,
                cleanup_timeout=3,
                on_spawn=acknowledged,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        assert isinstance(caught.value.__cause__, subprocess.TimeoutExpired)
        assert alarms == [signal.SIGALRM]
        _gone(json.loads(state.read_text())["group"])
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        signal.setitimer(signal.ITIMER_REAL, *previous_timer)


def test_cancellation_reaps_owned_leader_before_returning():
    spawned = []
    with pytest.raises(InterruptedError, match="cancelled"):
        owned_process.run_process_group(
            [sys.executable, "-c", "import time; time.sleep(120)"],
            timeout=5,
            on_spawn=spawned.append,
            cancelled=lambda: bool(spawned),
        )
    assert len(spawned) == 1
    with pytest.raises(ProcessLookupError):
        os.kill(spawned[0], 0)
