import asyncio
import concurrent.futures
import threading
import time

import pytest

from alphacore.execution.cancellation import (
    OperationCancelled,
    OperationControl,
    OperationDeadlineExceeded,
)
from alphacore.execution.concurrency import (
    AdmissionQueueFull,
    ConflictClaim,
    OwnerClosed,
    OwnerProcessMismatch,
    ResourceLimits,
    ResourceOwner,
    ResourceSnapshot,
    Settlement,
    WorkProtocolError,
)
from alphacore.execution.thread_work import ThreadWork


class ManualWork:
    """Independent result and physical-stop acknowledgements, controlled by tests."""

    def __init__(self, operation_id):
        self.operation_id = operation_id
        self.value = concurrent.futures.Future()
        self.stopped = concurrent.futures.Future()
        self.cancel_seen = threading.Event()
        self.started = threading.Event()
        self.cancel_calls = []
        self.cancel_error = None
        self.result_error = None

    async def result(self):
        self.started.set()
        value = await asyncio.shield(asyncio.wrap_future(self.value))
        if self.result_error is not None:
            raise self.result_error
        return value

    async def settlement(self):
        return await asyncio.shield(asyncio.wrap_future(self.stopped))

    def request_cancel(self, reason):
        self.cancel_calls.append(reason)
        self.cancel_seen.set()
        if self.cancel_error is not None:
            raise self.cancel_error

    def complete(self, value=None, *, outcome="completed", cleanup_errors=()):
        if not self.value.done():
            self.value.set_result(value)
        if not self.stopped.done():
            self.stopped.set_result(
                Settlement(
                    self.operation_id, outcome, "acknowledged test worker exit", cleanup_errors
                )
            )


@pytest.fixture
def rig():
    owner = ResourceOwner({"model": ResourceLimits(2, 4), "tool": ResourceLimits(2, 4)})
    control = OperationControl("test")
    works = {}

    def submit(name, *, resource="model", conflicts=(), parent=control):
        work = ManualWork(name)
        works[name] = work
        handle = owner.submit(
            operation_id=name,
            resource=resource,
            factory=lambda child: work,
            control=parent,
            conflicts=conflicts,
        )
        return handle, work

    yield owner, submit, control
    for work in works.values():
        work.complete()
    report = owner.close(2)
    assert report.closed and not report.unresolved_operation_ids


async def result(handle):
    return await asyncio.wait_for(handle.result(), 3)


async def settled(handle):
    return await asyncio.wait_for(handle.settlement(), 3)


def test_reverse_completions_and_repeated_waiters(rig):
    _, submit, _ = rig
    first, a = submit("first")
    second, b = submit("second")

    async def scenario():
        b.complete("B")
        assert await result(second) == "B"
        assert not a.value.done()
        a.complete("A")
        assert await asyncio.gather(result(first), result(first)) == ["A", "A"]
        assert (await settled(first)).operation_id == "first"

    asyncio.run(scenario())


def test_queue_is_bounded_and_factory_does_not_start_while_waiting():
    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    control = OperationControl("run")
    active, waiting = ManualWork("active"), ManualWork("waiting")
    started = []

    def submit(name, work):
        def factory(child):
            started.append(name)
            return work

        return owner.submit(operation_id=name, resource="gpu", factory=factory, control=control)

    try:
        first = submit("active", active)
        second = submit("waiting", waiting)
        assert started == ["active"]
        with pytest.raises(AdmissionQueueFull):
            submit("overflow", ManualWork("overflow"))
        snap = owner.snapshot()[0]
        assert snap.running_operation_ids == ("active",)
        assert snap.pending_operation_ids == ("waiting",)
        active.complete(1)
        asyncio.run(settled(first))
        assert owner.snapshot()[0].running_operation_ids == ("waiting",)
        waiting.complete(2)
        assert asyncio.run(result(second)) == 2
    finally:
        active.complete()
        waiting.complete()
        assert owner.close(2).closed


def test_cancel_waiter_does_not_cancel_work_or_release_permit(rig):
    owner, submit, _ = rig
    handle, work = submit("working")

    async def scenario():
        waiter = asyncio.create_task(handle.result())
        await asyncio.sleep(0)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert not work.value.cancelled() and not work.cancel_calls
        assert owner.snapshot()[0].running_operation_ids == ("working",)
        work.complete("still available")
        assert await result(handle) == "still available"

    asyncio.run(scenario())


def test_request_cancel_is_idempotent_and_holds_permit_until_ack(rig):
    owner, submit, _ = rig
    handle, work = submit("remote")
    assert work.started.wait(2)
    handle.request_cancel("stop remote")
    handle.request_cancel("stop again")
    assert work.cancel_seen.wait(2)
    with pytest.raises(OperationCancelled, match="stop remote"):
        asyncio.run(result(handle))
    assert owner.snapshot()[0].running_operation_ids == ("remote",)
    assert work.cancel_calls == ["stop remote"]
    work.complete(outcome="cancelled")
    assert asyncio.run(settled(handle)).outcome == "cancelled"
    assert owner.snapshot()[0].running_operation_ids == ()


def test_cancel_pending_wakes_without_any_sibling_completion():
    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    root = OperationControl("run")
    active = ManualWork("active")
    started = []
    try:
        owner.submit(operation_id="active", resource="gpu", factory=lambda c: active, control=root)
        queued = owner.submit(
            operation_id="queued",
            resource="gpu",
            control=root,
            factory=lambda c: started.append(True),
        )
        queued.request_cancel("queued stopped")
        assert asyncio.run(settled(queued)).evidence == "never started"
        with pytest.raises(OperationCancelled, match="queued stopped"):
            asyncio.run(result(queued))
        assert not started and not active.stopped.done()
        assert owner.snapshot()[0].pending_operation_ids == ()
    finally:
        active.complete()
        assert owner.close(2).closed


def test_parent_stop_actively_wakes_all_children(rig):
    _, submit, root = rig
    a, wa = submit("a")
    b, wb = submit("b")
    c, wc = submit("c")
    assert wa.started.wait(2) and wb.started.wait(2)
    root.cancel("run ended")
    assert wa.cancel_seen.wait(2) and wb.cancel_seen.wait(2)
    assert asyncio.run(settled(c)).evidence == "never started"
    assert not wc.cancel_calls
    for handle in (a, b, c):
        with pytest.raises(OperationCancelled, match="run ended"):
            asyncio.run(result(handle))


def test_pending_deadline_wakes_without_sibling_completion():
    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    work = ManualWork("blocked")
    control = OperationControl("run")
    short = OperationControl("short", deadline=time.monotonic() + 0.1)
    calls = []
    try:
        owner.submit(
            operation_id="blocked", resource="gpu", factory=lambda c: work, control=control
        )
        handle = owner.submit(
            operation_id="deadline",
            resource="gpu",
            control=short,
            factory=lambda c: calls.append(True),
        )
        with pytest.raises(OperationDeadlineExceeded):
            asyncio.run(result(handle))
        assert asyncio.run(settled(handle)).evidence == "never started"
        assert not calls and not work.stopped.done()
    finally:
        work.complete()
        assert owner.close(2).closed


def test_running_deadline_does_not_fake_settlement(rig):
    owner, submit, _ = rig
    control = OperationControl("short", deadline=time.monotonic() + 0.1)
    handle, work = submit("deadline", parent=control)
    with pytest.raises(OperationDeadlineExceeded):
        asyncio.run(result(handle))
    assert work.cancel_seen.wait(2)
    assert owner.snapshot()[0].running_operation_ids == ("deadline",)
    work.complete(outcome="cancelled")
    asyncio.run(settled(handle))


def test_shared_readers_writer_fairness_and_unrelated_work(rig):
    owner, submit, _ = rig
    shared = (ConflictClaim("workspace", "shared"),)
    exclusive = (ConflictClaim("workspace"),)
    a, wa = submit("reader-a", conflicts=shared)
    b, wb = submit("reader-b", conflicts=shared)
    writer, ww = submit("writer", resource="tool", conflicts=exclusive)
    later, wl = submit("later-reader", resource="tool", conflicts=shared)
    unrelated, wu = submit("unrelated", resource="tool")
    snaps = {s.resource: s for s in owner.snapshot()}
    assert snaps["tool"].running_operation_ids == ("unrelated",)
    assert snaps["tool"].pending_operation_ids == ("writer", "later-reader")
    wa.complete()
    asyncio.run(settled(a))
    assert owner.snapshot()[1].pending_operation_ids == ("writer", "later-reader")
    wb.complete()
    asyncio.run(settled(b))
    assert owner.snapshot()[1].running_operation_ids == ("writer", "unrelated")
    ww.complete()
    asyncio.run(settled(writer))
    assert owner.snapshot()[1].pending_operation_ids == ()
    wl.complete()
    wu.complete()
    asyncio.run(settled(later))
    asyncio.run(settled(unrelated))


def test_multi_claim_admission_is_atomic_across_resources(rig):
    owner, submit, _ = rig
    a, wa = submit("a", conflicts=(ConflictClaim("A"),))
    both, wb = submit("both", resource="tool", conflicts=(ConflictClaim("A"), ConflictClaim("B")))
    b, wc = submit("b", resource="tool", conflicts=(ConflictClaim("B"),))
    # The blocked earlier multi-claim request also orders B; neither caller
    # holds one partial claim while trying to acquire the other.
    assert owner.snapshot()[1].running_operation_ids == ()
    assert owner.snapshot()[1].pending_operation_ids == ("both", "b")
    wa.complete()
    asyncio.run(settled(a))
    assert owner.snapshot()[1].running_operation_ids == ("both",)
    wb.complete()
    asyncio.run(settled(both))
    assert owner.snapshot()[1].running_operation_ids == ("b",)
    wc.complete()
    asyncio.run(settled(b))


def test_result_failure_and_cleanup_failure_preserve_primary(rig):
    _, submit, _ = rig
    handle, work = submit("failed")
    primary, cleanup = ValueError("provider failed"), OSError("cleanup failed")
    work.value.set_exception(primary)
    with pytest.raises(ValueError) as caught:
        asyncio.run(result(handle))
    assert caught.value is primary
    work.complete(outcome="failed", cleanup_errors=(cleanup,))
    assert asyncio.run(settled(handle)).cleanup_errors == (cleanup,)


def test_failed_stop_callback_is_reported_without_replacing_cancel(rig):
    _, submit, _ = rig
    handle, work = submit("failed-stop")
    assert work.started.wait(2)
    work.cancel_error = OSError("stop transport failed")
    handle.request_cancel("user stopped")
    with pytest.raises(OperationCancelled, match="user stopped"):
        asyncio.run(result(handle))
    assert work.cancel_seen.wait(2)
    work.complete()
    assert asyncio.run(settled(handle)).cleanup_errors == (work.cancel_error,)


def test_invalid_settlement_retains_capacity_until_explicit_reconciliation(rig):
    owner, submit, _ = rig
    handle, work = submit("unknown")
    work.value.set_result("answer")
    work.stopped.set_result(Settlement("wrong-id", "completed", "wrong worker"))

    async def scenario():
        assert await result(handle) == "answer"
        # A failed settlement observer is visible without turning it into a
        # false acknowledgement or releasing the physical permit.
        for _ in range(100):
            if owner.snapshot()[0].unknown_operation_ids:
                break
            await asyncio.sleep(0)
        assert owner.snapshot()[0].unknown_operation_ids == ("unknown",)
        assert owner.snapshot()[0].running_operation_ids == ("unknown",)
        with pytest.raises(WorkProtocolError):
            owner.reconcile(Settlement("other", "completed", "unrelated"))
        owner.reconcile(Settlement("unknown", "completed", "operator verified worker exit"))
        proof = await settled(handle)
        assert isinstance(proof.cleanup_errors[0], WorkProtocolError)

    asyncio.run(scenario())


def test_factory_failure_is_conservatively_unknown():
    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    control = OperationControl("run")
    failure = RuntimeError("factory failed after possibly starting work")

    def broken(child):
        raise failure

    handle = owner.submit(operation_id="unknown", resource="gpu", factory=broken, control=control)
    with pytest.raises(RuntimeError) as caught:
        asyncio.run(result(handle))
    assert caught.value is failure
    report = owner.close(0)
    assert not report.closed and report.unresolved_operation_ids == ("unknown",)
    owner.reconcile(Settlement("unknown", "failed", "confirmed no work started"))
    assert owner.close(2).closed


def test_close_retains_unknown_remote_and_rejects_new_work(rig):
    owner, submit, _ = rig
    handle, work = submit("remote")
    assert work.started.wait(2)
    report = owner.close(0)
    assert not report.closed and report.unresolved_operation_ids == ("remote",)
    with pytest.raises(OwnerClosed):
        submit("new")
    assert owner.snapshot()[0].running_operation_ids == ("remote",)
    work.complete(outcome="cancelled")
    asyncio.run(settled(handle))
    assert owner.close(2).closed
    assert owner.close(0).closed


def test_thread_work_cancelled_waiting_keeps_real_worker_capacity():
    owner = ResourceOwner({"cpu": ResourceLimits(1, 1)})
    release, started, second_started = threading.Event(), threading.Event(), threading.Event()
    control = OperationControl("run")

    def first(child):
        started.set()
        assert release.wait(3)
        return "finished"

    def second(child):
        second_started.set()
        return 2

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        try:
            a = owner.submit(
                operation_id="a",
                resource="cpu",
                control=control,
                factory=lambda child: ThreadWork("a", pool, first, child),
            )
            assert started.wait(2)
            b = owner.submit(
                operation_id="b",
                resource="cpu",
                control=control,
                factory=lambda child: ThreadWork("b", pool, second, child),
            )
            a.request_cancel()
            with pytest.raises(OperationCancelled):
                asyncio.run(result(a))
            assert not second_started.is_set()
            assert owner.snapshot()[0].running_operation_ids == ("a",)
            release.set()
            assert asyncio.run(settled(a)).outcome == "completed"
            assert asyncio.run(result(b)) == 2
            asyncio.run(settled(b))
        finally:
            release.set()
            assert owner.close(2).closed


def test_shared_owner_accepts_different_threads_and_caller_event_loops(rig):
    owner, submit, _ = rig

    def caller(name):
        handle, work = submit(name)
        work.complete(name)
        assert asyncio.run(result(handle)) == name
        return asyncio.run(settled(handle)).operation_id

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as callers:
        assert list(callers.map(caller, ["a", "b"])) == ["a", "b"]
    assert owner.snapshot()[0].running_operation_ids == ()


def test_duplicate_ids_rejected_after_completion(rig):
    _, submit, _ = rig
    handle, work = submit("same")
    work.complete()
    asyncio.run(settled(handle))
    with pytest.raises(ValueError, match="Duplicate operation_id"):
        submit("same")


def test_already_cancelled_and_expired_requests_do_not_start_factories(rig):
    owner, _, _ = rig
    cancelled = OperationControl("cancelled")
    cancelled.cancel()
    expired = OperationControl("expired", deadline=time.monotonic() - 1)
    calls = []
    for control, error in [(cancelled, OperationCancelled), (expired, OperationDeadlineExceeded)]:
        handle = owner.submit(
            operation_id=control.scope_id,
            resource="model",
            control=control,
            factory=lambda child: calls.append(True),
        )
        with pytest.raises(error):
            asyncio.run(result(handle))
        assert asyncio.run(settled(handle)).evidence == "never started"
    assert not calls and not owner.snapshot()[0].running_operation_ids


@pytest.mark.parametrize("value", [0, -1, True, 1.5])
def test_invalid_limits_rejected_without_starting_owner(value):
    with pytest.raises(ValueError):
        ResourceLimits(value, 1)
    with pytest.raises(ValueError):
        ResourceLimits(1, value)


def test_invalid_resource_and_duplicate_claims_fail_before_side_effects(rig):
    _, submit, _ = rig
    with pytest.raises(ValueError, match="Unknown resource"):
        submit("bad", resource="missing")
    with pytest.raises(ValueError, match="Duplicate conflict"):
        submit("bad", conflicts=(ConflictClaim("x"), ConflictClaim("x", "shared")))


def test_cancelling_settlement_waiter_does_not_lose_late_acknowledgement(rig):
    owner, submit, _ = rig
    handle, work = submit("settling")

    async def scenario():
        work.value.set_result("logical result")
        assert await result(handle) == "logical result"
        waiter = asyncio.create_task(handle.settlement())
        await asyncio.sleep(0)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert not work.stopped.cancelled()
        assert owner.snapshot()[0].running_operation_ids == ("settling",)
        work.complete()
        assert (await settled(handle)).outcome == "completed"

    asyncio.run(scenario())


def test_cancel_after_admission_before_factory_never_starts_effects(rig):
    owner, _, control = rig
    outer = ManualWork("outer")
    inner = []
    effects = []

    def factory(child):
        handle = owner.submit(
            operation_id="inner",
            resource="model",
            control=control,
            factory=lambda c: effects.append("must not start"),
        )
        inner.append(handle)
        handle.request_cancel("before factory")
        return outer

    handle = owner.submit(operation_id="outer", resource="model", factory=factory, control=control)
    try:
        assert outer.started.wait(2)
        assert asyncio.run(settled(inner[0])).evidence == "never started"
        assert not effects
    finally:
        outer.complete()
        asyncio.run(settled(handle))


def test_async_close_reports_errors_and_preserves_primary(rig):
    owner, submit, _ = rig
    handle, work = submit("cleanup")
    primary = ValueError("primary")
    cleanup = OSError("cleanup")
    work.value.set_exception(primary)

    async def scenario():
        with pytest.raises(ValueError) as caught:
            await result(handle)
        assert caught.value is primary
        work.complete(outcome="failed", cleanup_errors=(cleanup,))
        await settled(handle)
        report = await owner.aclose(2)
        assert report.closed
        assert [(e.operation_id, e.error) for e in report.cleanup_errors] == [("cleanup", cleanup)]

    asyncio.run(scenario())


def test_thread_work_failure_and_cancel_before_executor_start():
    owner = ResourceOwner({"cpu": ResourceLimits(2, 2)})
    root = OperationControl("run")
    release, started = threading.Event(), threading.Event()
    effects = []
    primary = ValueError("thread failed")

    def blocked(child):
        started.set()
        assert release.wait(3)
        raise primary

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        try:
            first = owner.submit(
                operation_id="blocked",
                resource="cpu",
                control=root,
                factory=lambda c: ThreadWork("blocked", pool, blocked, c),
            )
            assert started.wait(2)
            second = owner.submit(
                operation_id="not-started",
                resource="cpu",
                control=root,
                factory=lambda c: ThreadWork(
                    "not-started", pool, lambda x: effects.append(True), c
                ),
            )
            second.request_cancel()
            assert asyncio.run(settled(second)).outcome == "cancelled"
            assert not effects
            release.set()
            with pytest.raises(ValueError) as caught:
                asyncio.run(result(first))
            assert caught.value is primary
            assert asyncio.run(settled(first)).outcome == "failed"
        finally:
            release.set()
            assert owner.close(2).closed


def test_concurrent_closing_and_read_calls_do_not_strand_callers():
    for _ in range(10):
        owner = ResourceOwner({"cpu": ResourceLimits(1, 1)})
        barrier = threading.Barrier(4)

        def read():
            barrier.wait(timeout=2)
            try:
                owner.snapshot()
            except OwnerClosed:
                pass

        def close():
            barrier.wait(timeout=2)
            return owner.close(2)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            calls = [pool.submit(read) for _ in range(3)] + [pool.submit(close)]
            for call in calls:
                call.result(timeout=3)
        assert owner.close(2).closed


def test_claims_and_capacity_remain_held_when_result_wait_has_timed_out(rig):
    owner, submit, _ = rig
    a, wa = submit("timeout", conflicts=(ConflictClaim("session"),))
    b, wb = submit("next", resource="tool", conflicts=(ConflictClaim("session"),))
    assert wa.started.wait(2)
    timeout = TimeoutError("HTTP response timed out; remote state unknown")
    # Raise directly at the OwnedWork boundary: a fixture's wrap_future must
    # not itself replace the provider exception before Core observes it.
    wa.result_error = timeout
    wa.value.set_result(None)
    with pytest.raises(TimeoutError) as caught:
        asyncio.run(result(a))
    assert caught.value is timeout
    assert owner.snapshot()[1].pending_operation_ids == ("next",)
    assert not wb.started.is_set()
    wa.complete(outcome="failed")
    asyncio.run(settled(a))
    assert wb.started.wait(2)
    wb.complete()
    asyncio.run(settled(b))


def test_failed_settlement_observer_retains_primary_until_reconciled(rig):
    owner, submit, _ = rig
    handle, work = submit("broken-observer")
    primary = ValueError("primary result error")
    observation = OSError("settlement connection lost")
    work.value.set_exception(primary)
    work.stopped.set_exception(observation)
    with pytest.raises(ValueError) as caught:
        asyncio.run(result(handle))
    assert caught.value is primary
    report = owner.close(0)
    assert not report.closed and report.unresolved_operation_ids == ("broken-observer",)
    assert owner.snapshot()[0].running_operation_ids == ("broken-observer",)
    owner.reconcile(Settlement("broken-observer", "failed", "operator confirmed worker exit"))
    assert asyncio.run(settled(handle)).cleanup_errors == (observation,)


def test_async_factory_rejected_before_any_start(rig):
    owner, _, control = rig
    calls = []

    async def wrong(child):
        calls.append(True)

    with pytest.raises(TypeError):
        owner.submit(operation_id="async-factory", resource="model", factory=wrong, control=control)
    assert not calls
    assert owner.snapshot()[0].running_operation_ids == ()


def test_async_stop_hook_is_reported_without_unawaited_coroutine(rig):
    owner, submit, _ = rig
    handle, work = submit("async-stop")
    assert work.started.wait(2)

    async def wrong(reason):
        raise AssertionError("this coroutine must not be started")

    work.request_cancel = wrong
    handle.request_cancel()
    with pytest.raises(OperationCancelled):
        asyncio.run(result(handle))
    work.complete()
    proof = asyncio.run(settled(handle))
    assert isinstance(proof.cleanup_errors[0], WorkProtocolError)
    assert owner.snapshot()[0].running_operation_ids == ()


def test_owner_start_failure_closes_allocated_loop(monkeypatch):
    import alphacore.execution.concurrency as module

    loop = asyncio.new_event_loop()
    monkeypatch.setattr(module.asyncio, "new_event_loop", lambda: loop)

    def fail_start(thread):
        raise RuntimeError("thread creation failed")

    monkeypatch.setattr(module.threading.Thread, "start", fail_start)
    with pytest.raises(RuntimeError, match="thread creation failed"):
        ResourceOwner({"cpu": ResourceLimits(1, 1)})
    assert loop.is_closed()


def test_read_during_loop_close_window_raises_owner_closed(monkeypatch):
    owner = ResourceOwner({"cpu": ResourceLimits(1, 1)})
    loop_closed, release = threading.Event(), threading.Event()
    original_close = owner._loop.close

    def hold_after_loop_close():
        original_close()
        loop_closed.set()
        assert release.wait(3)

    monkeypatch.setattr(owner._loop, "close", hold_after_loop_close)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        closing = pool.submit(owner.close, 2)
        try:
            assert loop_closed.wait(2)
            with pytest.raises(OwnerClosed):
                owner.snapshot()
        finally:
            release.set()
        assert closing.result(timeout=3).closed


@pytest.mark.parametrize("error_type", [SystemExit, KeyboardInterrupt])
def test_adapter_base_exception_does_not_terminate_shared_owner(rig, error_type):
    owner, submit, _ = rig
    handle, work = submit("base-error")
    failure = error_type("worker stopped")
    work.value.set_exception(failure)
    with pytest.raises(error_type) as caught:
        handle._result.result(timeout=2)
    assert caught.value is failure
    assert owner.snapshot()[0].running_operation_ids == ("base-error",)
    work.complete(outcome="failed")
    assert asyncio.run(settled(handle)).outcome == "failed"


def test_settlement_base_exception_is_unknown_without_stopping_owner(rig):
    owner, submit, _ = rig
    handle, work = submit("observer-exit")
    failure = SystemExit("observer exited")
    work.value.set_result("logical success")
    work.stopped.set_exception(failure)
    assert asyncio.run(result(handle)) == "logical success"
    report = owner.close(0)
    assert report.unresolved_operation_ids == ("observer-exit",)
    owner.reconcile(Settlement("observer-exit", "completed", "independent completion proof"))
    assert asyncio.run(settled(handle)).cleanup_errors == (failure,)


def test_inherited_owner_and_handle_fail_before_touching_foreign_locks(rig, monkeypatch):
    import alphacore.execution.concurrency as module

    owner, submit, _ = rig
    handle, work = submit("process-local")
    pid = module.os.getpid()
    with monkeypatch.context() as patch:
        patch.setattr(module.os, "getpid", lambda: pid + 1)
        for call in (owner.snapshot, owner.close, handle.request_cancel):
            with pytest.raises(OwnerProcessMismatch):
                call()
        with pytest.raises(OwnerProcessMismatch):
            asyncio.run(handle.result())
        with pytest.raises(OwnerProcessMismatch):
            asyncio.run(handle.settlement())
    work.complete()
    asyncio.run(settled(handle))


def test_public_settlement_callbacks_and_blocking_waits_keep_owner_alive(rig, caplog):
    owner, submit, _ = rig
    handle, work = submit("callbacks")
    called = []

    def broken(proof):
        raise SystemExit("bad settlement subscriber")

    handle.add_settlement_callback(broken)
    handle.add_settlement_callback(lambda proof: called.append(proof.operation_id))
    assert not handle.settlement_done
    assert owner.resource_limits("model") == ResourceLimits(2, 4)
    work.complete("answer")
    assert handle.result_blocking(3) == "answer"
    assert handle.settlement_blocking(3).operation_id == "callbacks"
    assert handle.settlement_done
    # Round-trip the owner loop to include callback delivery.
    owner.snapshot()
    assert called == ["callbacks"]
    handle.add_settlement_callback(lambda proof: called.append("late"))
    assert called[-1] == "late"
    assert "bad settlement subscriber" in caplog.text


def test_thread_work_preserves_exact_timeout_error():
    owner = ResourceOwner({"cpu": ResourceLimits(1, 1)})
    error = TimeoutError("local timeout with provider attributes")
    error.request_id = "original-request"

    def fail(child):
        raise error

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        handle = owner.submit(
            operation_id="timeout",
            resource="cpu",
            control=OperationControl("run"),
            factory=lambda child: ThreadWork("timeout", pool, fail, child),
        )
        try:
            with pytest.raises(TimeoutError) as caught:
                asyncio.run(result(handle))
            assert caught.value is error
            assert caught.value.request_id == "original-request"
            assert asyncio.run(settled(handle)).outcome == "failed"
        finally:
            assert owner.close(2).closed


def test_cancelled_thread_settlement_observer_cannot_attest_running_worker():
    release, started = threading.Event(), threading.Event()

    def blocked(child):
        started.set()
        assert release.wait(3)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        work = ThreadWork("observer", pool, blocked, OperationControl("test"))
        assert started.wait(2)

        async def scenario():
            waiter = asyncio.create_task(work.settlement())
            await asyncio.sleep(0)
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert not work._future.done()
            release.set()
            assert (await asyncio.wait_for(work.settlement(), 2)).outcome == "completed"

        try:
            asyncio.run(scenario())
        finally:
            release.set()


def test_settlement_callback_observes_released_capacity_and_preserves_fifo():
    owner = ResourceOwner({"cpu": ResourceLimits(1, 1)})
    root = OperationControl("run")
    snapshots = []
    submitted = []
    order = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        try:
            # Fill running + pending so op2 must wait behind op1, then verify a
            # settlement callback on op1 sees op1 released and preserves FIFO.
            release_op1 = threading.Event()
            op1_started = threading.Event()

            def run_op1(child):
                op1_started.set()
                assert release_op1.wait(3)
                order.append("op1")
                return 1

            def run_named(name):
                def fn(child):
                    order.append(name)
                    return name

                return fn

            h1 = owner.submit(
                operation_id="op1",
                resource="cpu",
                control=root,
                conflicts=(ConflictClaim("slot"),),
                factory=lambda c: ThreadWork("op1", pool, run_op1, c),
            )
            assert op1_started.wait(2)
            h2 = owner.submit(
                operation_id="op2",
                resource="cpu",
                control=root,
                conflicts=(ConflictClaim("slot"),),
                factory=lambda c: ThreadWork("op2", pool, run_named("op2"), c),
            )

            def on_settle(proof):
                snapshots.append(owner.snapshot()[0])
                # op2 has already been drained into running, leaving the pending slot free for op3.
                h3 = owner.submit(
                    operation_id="op3",
                    resource="cpu",
                    control=root,
                    conflicts=(ConflictClaim("slot"),),
                    factory=lambda c: ThreadWork("op3", pool, run_named("op3"), c),
                )
                submitted.append(h3)

            h1.add_settlement_callback(on_settle)
            release_op1.set()
            assert h1.settlement_blocking(3).outcome == "completed"
            assert h2.settlement_blocking(3).outcome == "completed"
            assert len(submitted) == 1
            assert submitted[0].settlement_blocking(3).outcome == "completed"
            assert snapshots == [
                ResourceSnapshot(
                    resource="cpu",
                    running_operation_ids=("op2",),
                    pending_operation_ids=(),
                    unknown_operation_ids=(),
                )
            ]
            assert order == ["op1", "op2", "op3"]
        finally:
            release_op1.set()
            assert owner.close(2).closed
