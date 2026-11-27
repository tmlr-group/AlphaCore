"""Explicit OpenPI transport boundaries without application pins or numerical runtimes."""

import socket
import threading
import time
from contextlib import nullcontext
from contextvars import ContextVar
from types import SimpleNamespace

import pytest

from alphacore.generation.vla import openpi
from alphacore.generation.vla.openpi import BoundedOpenPIClient


@pytest.fixture
def port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(4)
        yield listener.getsockname()[1]


class Connection:
    instances = []

    def __init__(self, **kwargs):
        self.closed = 0
        self.calls = []
        self.endpoint = "ws://caller"
        self.options = kwargs
        type(self).instances.append(self)

    def get_server_metadata(self):
        return {"source": "explicit-fixture", "extra": "preserved"}

    def infer(self, value):
        self.calls.append(value)
        return {"actions": [[1, 2]], "receipt": "unmodified"}

    def close(self):
        self.closed += 1


@pytest.fixture(autouse=True)
def reset_connection():
    Connection.instances = []


@pytest.fixture(autouse=True)
def owned_call_workers(monkeypatch):
    workers = []

    class OwnedThread(threading.Thread):
        def start(self):
            super().start()
            workers.append(self)

    monkeypatch.setattr(
        openpi,
        "threading",
        SimpleNamespace(Thread=OwnedThread, Event=threading.Event, Lock=threading.Lock),
    )
    try:
        yield
    finally:
        for worker in workers:
            worker.join(5)
            assert not worker.is_alive(), "test-owned transport worker did not exit"


def expire_after_worker_entry(monkeypatch, entered):
    """Expire the real helper only after its provider has entered and blocked."""
    original = openpi._call_with_deadline
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(
        openpi, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=time.sleep)
    )

    def call_with_admission(fn, timeout_s, failure, **kwargs):
        assert kwargs.get("progress_probe") is None
        deadline = kwargs.get("deadline", clock.now + timeout_s)

        def expire():
            assert entered.wait(5), "provider did not enter before controlled expiry"
            clock.now = deadline + 1.0

        return original(fn, timeout_s, failure, **{**kwargs, "progress_probe": expire})

    monkeypatch.setattr(openpi, "_call_with_deadline", call_with_admission)


def options(port):
    return dict(
        host="127.0.0.1",
        port=port,
        expected={"source": "explicit-fixture"},
        startup_timeout_s=0.5,
        infer_timeout_s=0.5,
        validate_expected=dict,
        validate_metadata=lambda frame, expected: dict(frame),
        client_identity="test.Connection",
        client_factory=Connection,
    )


@pytest.mark.parametrize("missing", ["validate_expected", "validate_metadata", "client_identity"])
def test_identity_policy_must_be_explicit_before_connection(port, missing):
    values = options(port)
    del values[missing]
    with pytest.raises(TypeError):
        BoundedOpenPIClient(**values)
    assert Connection.instances == []


@pytest.mark.parametrize("field", ["validate_expected", "validate_metadata", "client_factory"])
def test_invalid_callbacks_fail_closed(port, field):
    values = {**options(port), field: None}
    with pytest.raises(TypeError, match="callable"):
        BoundedOpenPIClient(**values)
    assert Connection.instances == []


def test_actual_transport_preserves_raw_output_and_reported_identity(port):
    client = BoundedOpenPIClient(**options(port))
    try:
        assert client.infer({"observation": [3]}) == {"actions": [[1, 2]], "receipt": "unmodified"}
        assert client.provenance["server_reported"] == {
            "source": "explicit-fixture",
            "extra": "preserved",
        }
        assert client.provenance["client"] == "test.Connection"
        assert Connection.instances[0].calls == [{"observation": [3]}]
    finally:
        client.close()
        client.close()
    assert Connection.instances[0].closed == 1


def test_rejected_metadata_closes_owned_connection(port):
    def reject(frame, expected):
        raise ValueError("wrong caller identity")

    with pytest.raises(ValueError, match="wrong caller identity"):
        BoundedOpenPIClient(**{**options(port), "validate_metadata": reject})
    assert Connection.instances[0].closed == 1


def test_abandoned_handshake_closes_late_connection(port, monkeypatch):
    entered, release, closed = (threading.Event() for _ in range(3))
    expire_after_worker_entry(monkeypatch, entered)

    class LateConnection(Connection):
        def __init__(self, **kwargs):
            entered.set()
            assert release.wait(5), "test did not release the late constructor"
            super().__init__(**kwargs)

        def close(self):
            super().close()
            closed.set()

    try:
        with pytest.raises(TimeoutError, match="abandoned"):
            BoundedOpenPIClient(
                **{**options(port), "client_factory": LateConnection, "startup_timeout_s": 0.5}
            )
        assert entered.wait(5), "constructor did not enter"
    finally:
        release.set()
    assert closed.wait(5), "late connection was not closed"
    assert len(Connection.instances) == 1
    assert Connection.instances[0].closed == 1


def test_inference_timeout_closes_and_never_retries(port, monkeypatch):
    entered, release, completed = (threading.Event() for _ in range(3))

    class BlockingInference(Connection):
        def infer(self, value):
            self.calls.append(value)
            entered.set()
            assert release.wait(5), "test did not release inference"
            completed.set()
            return {"actions": [[1, 2]]}

    client = BoundedOpenPIClient(**{**options(port), "client_factory": BlockingInference})
    expire_after_worker_entry(monkeypatch, entered)
    try:
        with pytest.raises(TimeoutError, match="no retry"):
            client.infer({"observation": 3})
        assert entered.wait(5), "inference did not enter"
    finally:
        release.set()
    assert completed.wait(5), "inference worker did not complete"
    with pytest.raises(RuntimeError, match="closed"):
        client.infer({"observation": 4})
    assert len(Connection.instances[0].calls) == 1
    assert Connection.instances[0].closed == 1


@pytest.mark.parametrize("value", [None, [], "identity"])
def test_expected_validator_invalid_return_rejects_before_acquisition(port, value):
    with pytest.raises(TypeError, match="validate_expected must return a mapping"):
        BoundedOpenPIClient(**{**options(port), "validate_expected": lambda _: value})
    assert Connection.instances == []


@pytest.mark.parametrize("value", [None, [], "identity"])
def test_metadata_validator_invalid_return_releases_acquisition(port, value):
    with pytest.raises(TypeError, match="validate_metadata must return a mapping"):
        BoundedOpenPIClient(**{**options(port), "validate_metadata": lambda frame, expected: value})
    assert len(Connection.instances) == 1
    assert Connection.instances[0].closed == 1


def test_validator_results_are_snapshots(port):
    expected = {"source": "explicit-fixture"}
    metadata = {"source": "explicit-fixture", "extra": "preserved"}
    client = BoundedOpenPIClient(
        **{
            **options(port),
            "validate_expected": lambda _: expected,
            "validate_metadata": lambda frame, identity: metadata,
        }
    )
    try:
        expected["source"] = metadata["source"] = "changed-after-validation"
        assert client.provenance["expected"]["source"] == "explicit-fixture"
        assert client.provenance["server_reported"]["source"] == "explicit-fixture"
    finally:
        client.close()


@pytest.mark.parametrize("caller_pause", ["start", "join"])
@pytest.mark.parametrize("completion", [0.5, 2.0])
@pytest.mark.parametrize("raises", [False, True])
def test_deadline_uses_worker_completion_not_caller_observation(
    monkeypatch, caller_pause, completion, raises
):
    clock = SimpleNamespace(now=0.0)
    entered, release = threading.Event(), threading.Event()
    real_thread = threading.Thread
    workers = []
    calls = []
    provider_error = ValueError("original provider failure")

    def provider():
        entered.set()
        assert release.wait(5), "test did not release the worker"
        clock.now = completion
        calls.append(completion)
        if raises:
            raise provider_error
        return "provider result"

    class ScheduledThread(real_thread):
        def start(self):
            workers.append(self)
            super().start()
            assert entered.wait(5), "worker did not enter"
            if caller_pause == "start":
                self.finish_before_caller_resumes()

        def finish_before_caller_resumes(self):
            release.set()
            real_thread.join(self, 5)
            assert not self.is_alive(), "worker did not finish"
            clock.now = 3.0

        def join(self, timeout=None):
            if caller_pause == "join" and not release.is_set():
                self.finish_before_caller_resumes()
            else:
                real_thread.join(self, timeout)

    # Patch only this transport's bindings, never threading's global clock.
    monkeypatch.setattr(openpi, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(openpi, "threading", SimpleNamespace(Thread=ScheduledThread))
    try:
        if completion > 1:
            with pytest.raises(TimeoutError, match="abandoned.*no retry"):
                openpi._call_with_deadline(provider, 1.0, "Provider")
        elif raises:
            with pytest.raises(ValueError) as caught:
                openpi._call_with_deadline(provider, 1.0, "Provider")
            assert caught.value is provider_error
        else:
            assert openpi._call_with_deadline(provider, 1.0, "Provider") == "provider result"
    finally:
        release.set()
        for worker in workers:
            real_thread.join(worker, 5)
            assert not worker.is_alive()
    assert calls == [completion]
    assert clock.now == 3.0


def test_expired_absolute_deadline_never_dispatches_provider(monkeypatch):
    monkeypatch.setattr(openpi, "time", SimpleNamespace(monotonic=lambda: 2.0))
    calls = []
    with pytest.raises(TimeoutError, match="abandoned.*no retry"):
        openpi._call_with_deadline(lambda: calls.append(True), 10.0, "Provider", deadline=1.0)
    assert calls == []


def test_deadline_worker_keeps_caller_context():
    identity = ContextVar("provider_identity", default="missing")
    token = identity.set("caller")
    try:
        assert openpi._call_with_deadline(identity.get, 5.0, "Provider") == "caller"
    finally:
        identity.reset(token)


def test_startup_keeps_absolute_deadline_before_handshake_dispatch(monkeypatch):
    clock = SimpleNamespace(now=0.0)
    calls = []
    original = openpi._call_with_deadline

    def factory(**kwargs):
        calls.append(kwargs)
        return Connection(**kwargs)

    def delayed_dispatch(fn, timeout_s, failure, **kwargs):
        clock.now = 2.0
        return original(fn, timeout_s, failure, **kwargs)

    monkeypatch.setattr(openpi, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(
        openpi, "socket", SimpleNamespace(create_connection=lambda *args, **kwargs: nullcontext())
    )
    monkeypatch.setattr(openpi, "_call_with_deadline", delayed_dispatch)
    with pytest.raises(TimeoutError, match="abandoned.*no retry"):
        client = BoundedOpenPIClient(
            **{
                **options(0),
                "startup_timeout_s": 1.0,
                "client_factory": factory,
            }
        )
        client.close()
    assert calls == []
    assert Connection.instances == []


@pytest.mark.parametrize("failure_type", [TimeoutError, RuntimeError])
@pytest.mark.parametrize("close_fails", [False, True])
def test_handshake_failure_releases_already_acquired_client(monkeypatch, failure_type, close_fails):
    primary = failure_type("primary acquisition failure")

    class AcquiredConnection(Connection):
        def close(self):
            super().close()
            if close_fails:
                raise OSError("secondary close failure")

    def failure_after_acquisition(fn, *args, **kwargs):
        fn()
        raise primary

    monkeypatch.setattr(
        openpi, "socket", SimpleNamespace(create_connection=lambda *args, **kwargs: nullcontext())
    )
    monkeypatch.setattr(openpi, "_call_with_deadline", failure_after_acquisition)
    with pytest.raises(failure_type) as caught:
        BoundedOpenPIClient(**{**options(0), "client_factory": AcquiredConnection})
    assert caught.value is primary
    assert len(Connection.instances) == 1
    assert Connection.instances[0].closed == 1


@pytest.mark.parametrize("close_fails", [False, True])
def test_probe_cancellation_closes_client_acquired_after_abandonment(monkeypatch, close_fails):
    entered, release, closed = (threading.Event() for _ in range(3))
    primary = RuntimeError("owned service exited")

    class LateConnection(Connection):
        def __init__(self, **kwargs):
            entered.set()
            assert release.wait(5), "test did not release the late constructor"
            super().__init__(**kwargs)

        def close(self):
            super().close()
            closed.set()
            if close_fails:
                raise OSError("secondary close failure")

    def process_probe():
        if entered.is_set():
            raise primary

    monkeypatch.setattr(
        openpi, "socket", SimpleNamespace(create_connection=lambda *args, **kwargs: nullcontext())
    )
    try:
        with pytest.raises(RuntimeError) as caught:
            BoundedOpenPIClient(
                **{
                    **options(0),
                    "startup_timeout_s": 5.0,
                    "startup_probe": process_probe,
                    "client_factory": LateConnection,
                }
            )
        assert caught.value is primary
    finally:
        release.set()
    assert closed.wait(5), "cancelled acquisition was not closed"
    assert len(Connection.instances) == 1
    assert Connection.instances[0].closed == 1
