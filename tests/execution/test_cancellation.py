import concurrent.futures
import threading
import time

import pytest

from alphacore.execution.cancellation import (
    CancellationToken,
    OperationCancelled,
    OperationControl,
    OperationDeadlineExceeded,
)


def test_existing_sandbox_token_is_the_same_dependency_free_type():
    from alphacore.execution.sandbox.base import CancellationToken as SandboxToken

    assert SandboxToken is CancellationToken
    token = SandboxToken()
    assert not token.cancelled and not token.wait(0)
    token.cancel()
    assert token.cancelled and token.wait(0)


def test_callback_unsubscribe_reentrancy_failure_and_late_subscription(caplog):
    token = CancellationToken()
    calls = []
    remove = token.add_callback(lambda: calls.append("removed"))
    remove()
    remove()

    def broken():
        raise RuntimeError("subscriber failed")

    token.add_callback(broken)
    token.add_callback(lambda: token.add_callback(lambda: calls.append("reentrant")))
    token.add_callback(lambda: calls.append("last"))
    token.cancel()
    token.cancel()
    token.add_callback(lambda: calls.append("late"))
    assert calls == ["reentrant", "last", "late"]
    assert "subscriber failed" in caplog.text


def test_subscription_racing_cancel_never_loses_notification():
    for _ in range(30):
        token = CancellationToken()
        barrier = threading.Barrier(2)
        calls = []

        def subscribe():
            barrier.wait(timeout=2)
            token.add_callback(lambda: calls.append(True))

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(subscribe)
            barrier.wait(timeout=2)
            token.cancel()
            task.result(timeout=2)
        assert calls == [True]


def test_parent_stop_wakes_child_but_child_stop_is_isolated():
    parent = OperationControl("run", deadline=time.monotonic() + 30)
    first, second = parent.child("first"), parent.child("second", deadline=parent.deadline + 20)
    assert first.deadline == second.deadline == parent.deadline
    first.cancel("first stopped")
    assert not parent.cancelled and not second.cancelled
    with pytest.raises(OperationCancelled, match="first stopped"):
        first.check()
    parent.cancel("run stopped")
    assert second.wait(0)
    assert second.reason == "run stopped"
    assert first.reason == "first stopped"
    first.close()
    second.close()


def test_deadline_is_absolute_and_cannot_be_extended():
    parent = OperationControl("parent", deadline=time.monotonic() - 1)
    child = parent.child("child", deadline=time.monotonic() + 30)
    with pytest.raises(OperationDeadlineExceeded):
        child.check()
    with pytest.raises(AttributeError):
        child.deadline = time.monotonic() + 60
    child.close()


@pytest.mark.parametrize("deadline", [True, "tomorrow", float("inf"), float("nan")])
def test_invalid_deadline_is_rejected(deadline):
    with pytest.raises(ValueError):
        OperationControl("invalid", deadline=deadline)
