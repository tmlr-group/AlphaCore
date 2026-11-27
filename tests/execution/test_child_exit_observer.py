"""Asynchronous owners can observe a real child without surrendering its PID."""

import os
import signal
import subprocess
import sys

import pytest

from alphacore.execution.owned_process import ChildExitObserver, ProcessGroupCleanupError


@pytest.mark.parametrize("returncode", [0, 17, -signal.SIGTERM])
def test_exit_observation_preserves_the_status_for_the_only_reaper(returncode):
    observer = ChildExitObserver()
    child = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.exit(int(sys.stdin.readline()))"],
        stdin=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        observer.attach(child.pid)
        with pytest.raises(subprocess.TimeoutExpired):
            observer.wait(0, child.args)
        if returncode < 0:
            os.kill(child.pid, -returncode)
        else:
            child.stdin.write(f"{returncode}\n".encode())
            child.stdin.flush()
        observer.wait(3, child.args)
        assert child.returncode is None
        observer.wait(0, child.args)
        assert child.returncode is None
        assert child.wait(timeout=3) == returncode
    finally:
        observer.close()
        if child.returncode is None:
            os.kill(child.pid, signal.SIGKILL)
            child.wait(timeout=3)
        child.stdin.close()


def test_linux_observer_refuses_a_child_consumed_by_another_reaper():
    if not callable(getattr(os, "waitid", None)):
        pytest.skip("waitid reports lost child ownership; kqueue retains its exit event")
    observer = ChildExitObserver()
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        observer.attach(child.pid)
        child.wait(timeout=3)
        with pytest.raises(ProcessGroupCleanupError, match="Another reaper"):
            observer.wait(0, child.args)
    finally:
        observer.close()
