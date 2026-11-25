import asyncio
import concurrent.futures
import json
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from alphacore.execution.cancellation import (
    OperationCancelled,
    OperationControl,
    OperationDeadlineExceeded,
)
from alphacore.execution.concurrency import (
    AdmissionQueueFull,
    OwnerProcessMismatch,
    ResourceLimits,
    ResourceOwner,
    Settlement,
    WorkProtocolError,
)
from alphacore.generation import (
    BackendCapabilities,
    CapabilityError,
    GenerationBackend,
    GenerationCleanupError,
    GenerationDispatchCapabilities,
    GenerationDispatcher,
    GenerationError,
    GenerationRequest,
    GenerationResponse,
    OpenAICompatibleGenerationBackend,
    SamplingOptions,
    VerlLLMServerGenerationBackend,
)


def request(name):
    return GenerationRequest(
        name, "model", [{"role": "user", "content": name}], SamplingOptions(0, 8)
    )


def until(predicate):
    end = time.monotonic() + 3
    while not predicate():
        assert time.monotonic() < end
        time.sleep(0.001)


class Client:
    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.started = {}
        self.releases = {}
        self.calls = []
        self.active = self.peak = self.closed = 0
        self.lock = threading.Lock()
        self.error = None
        self.bad_response = False

    def with_options(self, **options):
        return self

    def create(self, **kwargs):
        name = kwargs["messages"][0]["content"]
        with self.lock:
            self.calls.append(name)
            self.active += 1
            self.peak = max(self.peak, self.active)
            event = self.started.setdefault(name, threading.Event())
            event.set()
        try:
            gate = self.releases.get(name)
            if gate is not None:
                assert gate.wait(4)
            if self.error is not None:
                raise self.error
            choice = SimpleNamespace(message=SimpleNamespace(content=name), finish_reason="stop")
            return SimpleNamespace(choices=[choice, choice] if self.bad_response else [choice])
        finally:
            with self.lock:
                self.active -= 1

    def close(self):
        assert self.active == 0
        self.closed += 1


def backend(client, *, retries=0, max_concurrency=4):
    return OpenAICompatibleGenerationBackend(
        base_url="http://example.invalid/v1",
        client_factory=lambda **kw: client,
        max_retries=retries,
        max_concurrency=max_concurrency,
    )


@pytest.fixture
def pool():
    owner = ResourceOwner({"gpu": ResourceLimits(2, 8)})
    dispatchers, clients = [], []

    def bind(client=None):
        client = client or Client()
        clients.append(client)
        d = GenerationDispatcher(backend(client), owner=owner, resource="gpu", owns_backend=True)
        dispatchers.append(d)
        return d, client

    yield owner, bind
    for c in clients:
        for gate in c.releases.values():
            gate.set()
    for d in dispatchers:
        report = d.close(3)
        # Unknown transport failures are reconciled explicitly in their tests.
        assert report.closed and not report.cleanup_errors
    assert owner.close(3).closed


def test_sync_async_single_and_batch_share_one_owner(pool):
    owner, bind = pool
    first, a = bind()
    second, b = bind()
    a.releases = {name: threading.Event() for name in ("a", "b")}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as callers:
        f = callers.submit(first.backend.generate_batch, [request("a"), request("b")])
        until(lambda: len(a.calls) == 2)
        other = callers.submit(lambda: asyncio.run(second.backend.agenerate(request("c"))))
        until(lambda: bool(owner.snapshot()[0].pending_operation_ids))
        assert not b.calls
        a.releases["b"].set()
        assert other.result(timeout=3).content == "c"
        assert not f.done()
        a.releases["a"].set()
        assert [r.content for r in f.result(timeout=3)] == ["a", "b"]
    assert a.peak == 2
    assert first.backend.run_identity["generation_dispatch"]["max_running"] == 2


def test_pending_cancel_never_reaches_provider(pool):
    owner, bind = pool
    d, c = bind()
    c.releases = {name: threading.Event() for name in ("a", "b")}
    a, b = d.submit(request("a")), d.submit(request("b"))
    until(lambda: len(c.calls) == 2)
    queued = d.submit(request("queued"))
    queued.request_cancel("stop queued")
    assert queued.settlement_blocking(3).evidence == "never started"
    with pytest.raises(OperationCancelled):
        queued.result_blocking(3)
    assert c.calls == ["a", "b"] or c.calls == ["b", "a"]
    for gate in c.releases.values():
        gate.set()
    a.settlement_blocking(3)
    b.settlement_blocking(3)


def test_cancel_running_retains_client_and_capacity_until_complete_response(pool):
    owner, bind = pool
    d, c = bind()
    c.releases["running"] = threading.Event()
    handle = d.submit(request("running"))
    until(lambda: c.active == 1)
    report = d.close(0)
    assert not report.closed and report.unresolved_operation_ids
    assert c.closed == 0 and owner.snapshot()[0].running_operation_ids
    with pytest.raises(OperationCancelled):
        handle.result_blocking(3)
    c.releases["running"].set()
    handle.settlement_blocking(3)
    assert d.close(3).closed
    assert c.closed == 1
    assert owner.snapshot()[0].running_operation_ids == ()


def test_transport_timeout_is_unknown_until_explicit_acknowledgement(pool):
    owner, bind = pool
    d, c = bind()
    primary = TimeoutError("provider timeout")
    c.error = primary
    h = d.submit(request("timeout"))
    with pytest.raises(TimeoutError) as caught:
        h.result_blocking(3)
    assert caught.value is primary
    until(lambda: bool(owner.snapshot()[0].unknown_operation_ids))
    assert not d.close(0).closed
    assert c.closed == 0 and owner.snapshot()[0].running_operation_ids
    owner.reconcile(Settlement(h.operation_id, "failed", "operator confirmed remote request ended"))
    h.settlement_blocking(3)
    assert d.close(3).closed and c.closed == 1


def test_parse_error_after_complete_response_is_physically_settled(pool):
    owner, bind = pool
    d, c = bind()
    c.bad_response = True
    h = d.submit(request("bad"))
    with pytest.raises(GenerationError, match="expected 1 choice"):
        h.result_blocking(3)
    assert h.settlement_blocking(3).outcome == "failed"
    assert not owner.snapshot()[0].unknown_operation_ids


def test_duplicate_batch_preflight_precedes_any_provider_work(pool):
    _, bind = pool
    d, c = bind()
    with pytest.raises(GenerationError, match="duplicate request_id"):
        d.backend.generate_batch([request("same"), request("same")])
    with pytest.raises(GenerationError, match="duplicate request_id"):
        asyncio.run(d.backend.agenerate_batch([request("same"), request("same")]))
    assert not c.calls


def test_new_dispatch_does_not_enable_retrying_transport(pool):
    owner, _ = pool
    raw = backend(Client(), retries=1)
    with pytest.raises(CapabilityError):
        GenerationDispatcher(raw, owner=owner, resource="gpu")
    raw.close()


def test_mutation_after_submit_cannot_change_queued_request(pool):
    _, bind = pool
    d, c = bind()
    c.releases = {name: threading.Event() for name in ("a", "b")}
    for name in ("a", "b"):
        d.submit(request(name))
    until(lambda: len(c.calls) == 2)
    req = request("frozen")
    h = d.submit(req)
    req.messages[0]["content"] = "mutated"
    for gate in c.releases.values():
        gate.set()
    assert h.result_blocking(3).content == "frozen"
    h.settlement_blocking(3)


def test_verl_uses_one_persistent_loop_and_keeps_native_tokens():
    owner = ResourceOwner({"gpu": ResourceLimits(2, 8)})

    class AsyncClient:
        def __init__(self):
            self.loops = []

        async def generate(self, request_id, *, prompt_ids, sampling_params):
            self.loops.append(asyncio.get_running_loop())
            return SimpleNamespace(token_ids=[7], log_probs=[-0.2], stop_reason="completed")

    class Tokenizer:
        def apply_chat_template(self, conversation, *, add_generation_prompt, tokenize):
            return [1, 2]

        def decode(self, ids):
            return "decoded"

    client = AsyncClient()
    raw = VerlLLMServerGenerationBackend(
        client,
        Tokenizer(),
        model_name="model",
        tokenizer_id="tok",
        weights_version="v1",
    )
    d = GenerationDispatcher(raw, owner=owner, resource="gpu")
    try:
        first = d.backend.generate(request("sync"))
        second = asyncio.run(d.backend.agenerate(request("async")))
        assert client.loops[0] is client.loops[1]
        assert first.prompt_token_ids == second.prompt_token_ids == (1, 2)
        assert first.response_token_ids == second.response_token_ids == (7,)
        assert first.response_logprobs == (-0.2,)
        assert second.provenance.weights_version == "v1"
        d.backend.update_weights_version("v2")
        assert d.backend.current_provenance.weights_version == "v2"
    finally:
        assert d.close(3).closed
        assert owner.close(3).closed


def test_stalled_verl_keeps_permit_until_confirmed_stop_and_local_cleanup():
    started = threading.Event()
    remote_stopped = threading.Event()
    cleanup_started = threading.Event()
    allow_cleanup = threading.Event()
    calls = []

    class StalledClient:
        async def generate(self, request_id, *, prompt_ids, sampling_params):
            calls.append(request_id)
            if request_id == "stalled":
                started.set()
                try:
                    while not allow_cleanup.is_set():
                        await asyncio.sleep(0.001)
                except asyncio.CancelledError:
                    assert remote_stopped.is_set()
                    cleanup_started.set()
                    while not allow_cleanup.is_set():
                        await asyncio.sleep(0.001)
                    raise
            return SimpleNamespace(token_ids=[7], log_probs=[-0.2], stop_reason="completed")

    tokenizer = SimpleNamespace(
        apply_chat_template=lambda *args, **kwargs: [1, 2], decode=lambda ids: "decoded"
    )
    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    raw = VerlLLMServerGenerationBackend(
        StalledClient(),
        tokenizer,
        model_name="model",
        tokenizer_id="tok",
        weights_version="v1",
        max_concurrency=1,
    )
    dispatcher = GenerationDispatcher(raw, owner=owner, resource="gpu")
    try:
        control = OperationControl("stalled", deadline=time.monotonic() + 1)
        stalled = dispatcher.submit(request("stalled"), control=control)
        assert started.wait(2)
        queued = dispatcher.submit(request("next"))
        proof = Settlement(stalled.operation_id, "failed", "Provider confirmed request stopped")
        with pytest.raises(WorkProtocolError, match="can be reconciled"):
            owner.reconcile(proof)

        with pytest.raises(OperationDeadlineExceeded):
            stalled.result_blocking(3)
        assert not stalled.settlement_done
        assert owner.snapshot()[0].running_operation_ids == (stalled.operation_id,)
        assert owner.snapshot()[0].pending_operation_ids == (queued.operation_id,)
        assert not cleanup_started.is_set() and calls == ["stalled"]

        remote_stopped.set()
        owner.reconcile(proof)
        assert cleanup_started.wait(2)
        assert owner.snapshot()[0].running_operation_ids == (stalled.operation_id,)
        assert not stalled.settlement_done and calls == ["stalled"]
        with pytest.raises(WorkProtocolError, match="can be reconciled"):
            owner.reconcile(proof)
        allow_cleanup.set()
        assert stalled.settlement_blocking(3) == proof
        with pytest.raises(OperationDeadlineExceeded):
            stalled.result_blocking(3)
        assert queued.result_blocking(3).content == "decoded"
        assert queued.settlement_blocking(3).outcome == "completed"
        assert calls == ["stalled", "next"]
    finally:
        allow_cleanup.set()
        report = dispatcher.close(3)
        owner_report = owner.close(3)
        assert report.closed and not report.cleanup_errors
        assert owner_report.closed and not owner_report.cleanup_errors


def test_borrowed_backend_is_not_closed(pool):
    owner, _ = pool
    c = Client()
    raw = backend(c)
    d = GenerationDispatcher(raw, owner=owner, resource="gpu")
    assert d.backend.generate(request("borrowed")).content == "borrowed"
    assert d.close(3).closed
    assert c.closed == 0
    raw.close()


def test_no_double_binding_a_facade(pool):
    owner, bind = pool
    d, _ = bind()
    with pytest.raises(TypeError, match="unbound"):
        GenerationDispatcher(d.backend, owner=owner, resource="gpu")


def test_async_wait_cancellation_keeps_physical_ownership_and_other_submissions(pool):
    owner, bind = pool
    d, c = bind()
    c.releases["cancel"] = threading.Event()

    async def scenario():
        waiting = asyncio.create_task(d.backend.agenerate(request("cancel")))
        while not c.calls:
            await asyncio.sleep(0.001)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert owner.snapshot()[0].running_operation_ids
        # A stopped caller does not cancel the shared dispatcher scope.
        assert (await d.backend.agenerate(request("other"))).content == "other"
        c.releases["cancel"].set()

    asyncio.run(scenario())


def test_owned_client_close_failure_is_reported_once():
    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    c = Client()
    failure = OSError("client cleanup failed")

    def close():
        c.closed += 1
        raise failure

    c.close = close
    d = GenerationDispatcher(backend(c), owner=owner, resource="gpu", owns_backend=True)
    assert d.backend.generate(request("answer")).content == "answer"
    with pytest.raises(GenerationCleanupError) as caught:
        d.backend.close()
    assert caught.value.report.cleanup_errors[0].error is failure
    assert not d.close(0).closed and c.closed == 1
    assert owner.close(3).closed


def test_batch_admission_failure_cancels_accepted_prefix_without_unbounded_queue():
    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    c = Client()
    c.releases = {name: threading.Event() for name in ("a", "b", "c")}
    d = GenerationDispatcher(backend(c), owner=owner, resource="gpu", owns_backend=True)
    try:
        with pytest.raises(AdmissionQueueFull):
            d.backend.generate_batch([request(n) for n in ("a", "b", "c")])
        assert "c" not in c.calls
        for gate in c.releases.values():
            gate.set()
    finally:
        for gate in c.releases.values():
            gate.set()
        assert d.close(3).closed
        assert owner.close(3).closed


def test_deadline_control_is_applied_to_this_request_only(pool):
    _, bind = pool
    d, c = bind()
    control = OperationControl("expired", deadline=time.monotonic() - 1)
    h = d.submit(request("expired"), control=control)
    with pytest.raises(TimeoutError):
        h.result_blocking(3)
    assert h.settlement_blocking(3).evidence == "never started"
    assert d.backend.generate(request("fresh")).content == "fresh"
    assert c.calls == ["fresh"]


def test_async_backend_limit_and_cancel_wakeup_before_transport_admission():
    release = threading.Event()
    calls = []

    class LocalAsync(GenerationBackend):
        @property
        def capabilities(self):
            return BackendCapabilities(False, False, False, "local_engine")

        @property
        def dispatch_capabilities(self):
            return GenerationDispatchCapabilities("async", 1, remote=True)

        def _generate_batch(self, requests):
            raise AssertionError("must use public async entry point")

        async def agenerate_batch(self, requests):
            calls.append(requests[0].request_id)
            while not release.is_set():
                await asyncio.sleep(0.001)
            return [
                GenerationResponse(r.request_id, r.request_id, r.group_id, r.sample_id)
                for r in requests
            ]

        def update_weights_version(self, value):
            self.version = value

    owner = ResourceOwner({"gpu": ResourceLimits(2, 8)})
    raw = LocalAsync()
    d = GenerationDispatcher(raw, owner=owner, resource="gpu")
    try:
        first = d.submit(request("first"))
        until(lambda: bool(calls))
        waiting = d.submit(request("waiting"))
        assert len(owner.snapshot()[0].running_operation_ids) == 2
        with pytest.raises(GenerationError, match="Weights"):
            d.backend.update_weights_version("too-early")
        waiting.request_cancel("not needed")
        waiting.settlement_blocking(3)
        with pytest.raises(OperationCancelled):
            waiting.result_blocking(3)
        assert calls == ["first"] and not release.is_set()
        release.set()
        first.settlement_blocking(3)
        d.backend.update_weights_version("next")
        assert raw.version == "next"
    finally:
        release.set()
        assert d.close(3).closed
        assert owner.close(3).closed


def test_stream_observer_stop_before_http_call_is_known_not_started():
    root = OperationControl("stream")
    c = Client()

    def observer(event):
        if event["kind"] == "generation_started":
            root.cancel("stopped before stream dispatch")

    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    raw = OpenAICompatibleGenerationBackend(
        base_url="http://example.invalid/v1",
        client_factory=lambda **k: c,
        max_retries=0,
        stream=True,
        event_observer=observer,
    )
    d = GenerationDispatcher(raw, owner=owner, resource="gpu", control=root, owns_backend=True)
    try:
        handle = d.submit(request("never-started"))
        with pytest.raises(OperationCancelled):
            handle.result_blocking(3)
        assert handle.settlement_blocking(3).evidence == "Provider dispatch did not start"
        assert not c.calls
        assert not owner.snapshot()[0].unknown_operation_ids
    finally:
        assert d.close(3).closed
        assert owner.close(3).closed


def test_dispatcher_rejects_inherited_owner_before_scope_locks(pool, monkeypatch):
    import alphacore.execution.concurrency as concurrency

    _, bind = pool
    d, _ = bind()
    pid = concurrency.os.getpid()
    with monkeypatch.context() as patch:
        patch.setattr(concurrency.os, "getpid", lambda: pid + 1)
        for call in (lambda: d.submit(request("foreign")), d.close, d.request_stop):
            with pytest.raises(OwnerProcessMismatch):
                call()


def test_legacy_profile_cannot_be_reinterpreted_as_singleton_dispatch(pool):
    owner, _ = pool
    c = Client()
    policy = SimpleNamespace(
        validate_transport=lambda *a: None,
        stable_profile=lambda p: dict(p),
        local_identity=lambda *a, **k: {"declared": {}},
        validate_batch=lambda *a: None,
        check_deadline=lambda *a: None,
        validate_response=lambda p, r, i: r,
        request_options=lambda *a: {},
    )
    raw = OpenAICompatibleGenerationBackend(
        base_url="http://example.invalid/v1",
        client_factory=lambda **k: c,
        max_retries=0,
        local_profile={"mode": "bounded"},
        profile_policy=policy,
    )
    try:
        with pytest.raises(CapabilityError):
            GenerationDispatcher(raw, owner=owner, resource="gpu")
        assert not c.calls
    finally:
        raw.close()


def test_thread_transport_queue_cancel_is_known_without_provider_completion():
    owner = ResourceOwner({"gpu": ResourceLimits(2, 8)})
    c = Client()
    c.releases["first"] = threading.Event()
    d = GenerationDispatcher(
        backend(c, max_concurrency=1),
        owner=owner,
        resource="gpu",
        owns_backend=True,
    )
    try:
        first = d.submit(request("first"))
        until(lambda: c.active == 1)
        queued = d.submit(request("queued"))
        # The owner-loop round trip includes the queued work's factory before
        # cancelling its executor wait, rather than its earlier owner admission.
        owner.snapshot()
        queued.request_cancel()
        assert queued.settlement_blocking(3).evidence == "Provider dispatch did not start"
        assert c.calls == ["first"] and not c.releases["first"].is_set()
        c.releases["first"].set()
        first.settlement_blocking(3)
    finally:
        c.releases["first"].set()
        assert d.close(3).closed
        assert owner.close(3).closed


@pytest.mark.parametrize("fails", [False, True])
def test_uninstrumented_remote_failures_do_not_become_false_settlement(fails):
    error = TimeoutError("opaque remote transport failed")

    class Remote(GenerationBackend):
        @property
        def capabilities(self):
            return BackendCapabilities(False, False, False, "remote_engine")

        @property
        def dispatch_capabilities(self):
            return GenerationDispatchCapabilities("thread", remote=True)

        def _generate_batch(self, requests):
            if fails:
                raise error
            return [
                GenerationResponse(r.request_id, "complete", r.group_id, r.sample_id)
                for r in requests
            ]

    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    d = GenerationDispatcher(Remote(), owner=owner, resource="gpu")
    h = d.submit(request("opaque"))
    try:
        if fails:
            with pytest.raises(TimeoutError) as caught:
                h.result_blocking(3)
            assert caught.value is error
            until(lambda: bool(owner.snapshot()[0].unknown_operation_ids))
            assert not d.close(0).closed
            owner.reconcile(Settlement(h.operation_id, "failed", "operator confirmed completion"))
        else:
            assert h.result_blocking(3).content == "complete"
        h.settlement_blocking(3)
    finally:
        assert d.close(3).closed
        assert owner.close(3).closed


def test_later_response_does_not_erase_an_unconfirmed_earlier_attempt():
    class Once(Client):
        def create(self, **kwargs):
            self.error = TimeoutError("first attempt unknown") if not self.calls else None
            return super().create(**kwargs)

    c = Once()
    raw = backend(c)

    class RetryingWrapper(GenerationBackend):
        @property
        def capabilities(self):
            return raw.capabilities

        @property
        def dispatch_capabilities(self):
            return raw.dispatch_capabilities

        def _generate_batch(self, requests):
            try:
                raw.generate_batch(requests)
            except TimeoutError:
                pass
            return raw.generate_batch(requests)

    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    d = GenerationDispatcher(RetryingWrapper(), owner=owner, resource="gpu")
    h = d.submit(request("attempts"))
    try:
        with pytest.raises(GenerationError, match="previous provider attempt"):
            h.result_blocking(3)
        until(lambda: bool(owner.snapshot()[0].unknown_operation_ids))
        assert len(c.calls) == 2
        owner.reconcile(
            Settlement(h.operation_id, "failed", "operator confirmed both attempts ended")
        )
        h.settlement_blocking(3)
    finally:
        assert d.close(3).closed
        raw.close()
        assert owner.close(3).closed


@pytest.mark.parametrize(
    "kind", ["complete", "malformed", "http_error", "client_disconnect", "rejected"]
)
def test_real_sdk_dispatch_response_and_error_boundaries(kind):
    """Constructed HTTP transport; verifies the SDK boundary, not a live engine."""
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    received = []

    def respond(http_request):
        received.append(http_request)
        if kind == "http_error":
            return httpx.Response(503, json={"error": {"message": "fixture failure"}})
        if kind == "client_disconnect":
            return httpx.Response(499, json={"error": {"message": "client disconnected"}})
        if kind == "rejected":
            return httpx.Response(400, json={"error": {"message": "context_length_exceeded"}})
        return httpx.Response(
            200,
            json={
                "id": "fixture",
                "created": 0,
                "model": "model",
                "object": "chat.completion",
                "choices": []
                if kind == "malformed"
                else [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "complete"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(respond))
    raw = OpenAICompatibleGenerationBackend(
        base_url="http://example.invalid/v1",
        client_factory=lambda **options: openai.OpenAI(**options, http_client=client),
        max_retries=0,
    )
    owner = ResourceOwner({"policy": ResourceLimits(1, 2)})
    d = GenerationDispatcher(raw, owner=owner, resource="policy", owns_backend=True)
    h = d.submit(request("sdk"))
    try:
        if kind == "complete":
            assert h.result_blocking(3).content == "complete"
        elif kind == "malformed":
            with pytest.raises(GenerationError, match="no choices"):
                h.result_blocking(3)
        elif kind == "rejected":
            # A terminal client-error rejection is the provider's own evidence
            # for this request; it settles without operator reconciliation.
            with pytest.raises(openai.BadRequestError):
                h.result_blocking(3)
            until(lambda: h.settlement_done)
            proof = h.settlement_blocking(3)
            assert proof.outcome == "failed"
            assert proof.evidence == "Provider rejected the request: HTTP 400"
            assert not owner.snapshot()[0].unknown_operation_ids
        else:
            with pytest.raises(openai.APIStatusError) as caught:
                h.result_blocking(3)
            assert caught.value.status_code == (499 if kind == "client_disconnect" else 503)
            until(lambda: bool(owner.snapshot()[0].unknown_operation_ids))
            assert not d.close(0).closed and not client.is_closed
            owner.reconcile(
                Settlement(h.operation_id, "failed", "fixture confirmed provider stopped")
            )
        assert len(received) == 1  # No implicit SDK retry behind the owner permit.
        h.settlement_blocking(3)
    finally:
        assert d.close(3).closed
        assert client.is_closed
        assert owner.close(3).closed


def test_terminal_rejection_releases_permit_for_the_next_request():
    """One permit: a rejected request, then a valid one that runs unaided."""
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")

    def respond(http_request):
        if len(respond.calls) == 0:
            respond.calls.append(http_request)
            return httpx.Response(400, json={"error": {"message": "too long"}})
        respond.calls.append(http_request)
        return httpx.Response(
            200,
            json={
                "id": "fixture",
                "created": 0,
                "model": "model",
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "second answer"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    respond.calls = []
    client = httpx.Client(transport=httpx.MockTransport(respond))
    raw = OpenAICompatibleGenerationBackend(
        base_url="http://example.invalid/v1",
        client_factory=lambda **options: openai.OpenAI(**options, http_client=client),
        max_retries=0,
    )
    owner = ResourceOwner({"policy": ResourceLimits(1, 1)})
    d = GenerationDispatcher(raw, owner=owner, resource="policy", owns_backend=True)
    try:
        first = d.submit(request("first"))
        with pytest.raises(openai.BadRequestError):
            first.result_blocking(3)
        assert first.settlement_blocking(3).outcome == "failed"
        # No reconcile, no operator intervention: the released permit admits
        # the next request immediately.
        second = d.submit(request("second"))
        assert second.result_blocking(3).content == "second answer"
        assert len(respond.calls) == 2
        assert not owner.snapshot()[0].unknown_operation_ids
    finally:
        assert d.close(3).closed
        assert owner.close(3).closed


@pytest.mark.parametrize("asynchronous", [False, True])
def test_batch_reports_unknown_failure_while_sibling_waits_for_its_permit(asynchronous):
    client = Client()
    client.error = TimeoutError("unconfirmed transport")
    client.releases["first"] = threading.Event()
    owner = ResourceOwner({"gpu": ResourceLimits(1, 1)})
    dispatcher = GenerationDispatcher(backend(client), owner=owner, resource="gpu")
    items = [request("first"), request("second")]

    def generate():
        if asynchronous:
            return asyncio.run(dispatcher.backend.agenerate_batch(items))
        return dispatcher.backend.generate_batch(items)

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        batch = pool.submit(generate)
        try:
            until(lambda: owner.snapshot()[0].pending_operation_ids)
            client.releases["first"].set()
            with pytest.raises(TimeoutError) as caught:
                batch.result(2)
            assert caught.value is client.error
            until(lambda: not owner.snapshot()[0].pending_operation_ids)
            assert client.calls == ["first"]
        finally:
            client.releases["first"].set()
            until(lambda: owner.snapshot()[0].unknown_operation_ids)
            (operation_id,) = owner.snapshot()[0].unknown_operation_ids
            owner.reconcile(Settlement(operation_id, "failed", "fixture confirmed completion"))
            dispatcher.close()
            assert owner.close().closed


def test_complete_raw_http_response_settles_even_when_sdk_parse_fails(pool):
    owner, bind = pool
    client = Client()
    failure = ValueError("malformed buffered response")
    closed = threading.Event()

    def parse():
        raise failure

    wire = SimpleNamespace(headers={}, parse=parse, http_response=SimpleNamespace(close=closed.set))
    client.chat.completions.with_raw_response = SimpleNamespace(create=lambda **_: wire)
    dispatcher, _ = bind(client)
    handle = dispatcher.submit(request("bad-body"))
    try:
        with pytest.raises(ValueError) as caught:
            handle.result_blocking(2)
        assert caught.value is failure
        assert closed.is_set()
        assert handle.settlement_blocking(2).outcome == "failed"
        assert not owner.snapshot()[0].running_operation_ids
    finally:
        if owner.snapshot()[0].unknown_operation_ids:
            owner.reconcile(Settlement(handle.operation_id, "failed", "fixture response ended"))


@pytest.mark.parametrize("mode", ["thread", "async"])
def test_unknown_work_keeps_backend_slot_until_owner_reconciliation(mode):
    dispatched = []
    next_started = threading.Event()

    def start(name):
        dispatched.append(name)
        if name == "first":
            raise TimeoutError("connection lost while provider was still running")
        next_started.set()

    if mode == "thread":

        class SyncClient(Client):
            def create(self, **kwargs):
                start(kwargs["messages"][0]["content"])
                return super().create(**kwargs)

        raw = backend(SyncClient(), max_concurrency=1)
    else:

        class AsyncClient:
            async def generate(self, request_id, *, prompt_ids, sampling_params):
                start(request_id)
                return SimpleNamespace(token_ids=[7], log_probs=[-0.2], stop_reason="completed")

        tokenizer = SimpleNamespace(
            apply_chat_template=lambda *args, **kwargs: [1, 2], decode=lambda ids: "decoded"
        )
        raw = VerlLLMServerGenerationBackend(
            AsyncClient(), tokenizer, model_name="model", tokenizer_id="tok", max_concurrency=1
        )

    owner = ResourceOwner({"gpu": ResourceLimits(2, 2)})
    dispatcher = GenerationDispatcher(raw, owner=owner, resource="gpu", owns_backend=True)
    first = dispatcher.submit(request("first"))
    try:
        with pytest.raises(TimeoutError, match="connection lost"):
            first.result_blocking(2)
        until(lambda: owner.snapshot()[0].unknown_operation_ids == (first.operation_id,))
        second = dispatcher.submit(request("second"))
        assert owner.snapshot()[0].running_operation_ids == (
            first.operation_id,
            second.operation_id,
        )
        assert not next_started.wait(0.1)
        owner.reconcile(Settlement(first.operation_id, "failed", "fixture confirmed upstream stop"))
        assert second.result_blocking(2).content
        assert second.settlement_blocking(2).outcome == "completed"
        assert dispatched == ["first", "second"]
    finally:
        if owner.snapshot()[0].unknown_operation_ids:
            owner.reconcile(Settlement(first.operation_id, "failed", "fixture stopped"))
        assert dispatcher.close(2).closed
        assert owner.close(2).closed


@pytest.mark.parametrize("stream", [False, True])
def test_sdk_argument_rejection_never_enters_transport(stream):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    calls = []

    def respond(req):
        calls.append(req)
        return httpx.Response(400, json={"error": {"message": "context length"}})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    raw = OpenAICompatibleGenerationBackend(
        base_url="http://example.invalid/v1",
        max_retries=0,
        stream=stream,
        client_factory=lambda **options: openai.OpenAI(**options, http_client=client),
    )
    owner = ResourceOwner({"policy": ResourceLimits(1, 1)})
    dispatcher = GenerationDispatcher(raw, owner=owner, resource="policy", owns_backend=True)
    h = dispatcher.submit(replace(request("bad"), provider_options={"bogus_provider_option": True}))
    try:
        with pytest.raises(TypeError, match="bogus_provider_option"):
            h.result_blocking(2)
        assert not calls
        assert h.settlement_blocking(2).evidence == "Provider dispatch did not start"
        next_request = dispatcher.submit(request("valid arguments"))
        with pytest.raises(openai.BadRequestError):
            next_request.result_blocking(2)
        assert next_request.settlement_blocking(2).outcome == "failed"
        assert len(calls) == 1
    finally:
        if owner.snapshot()[0].unknown_operation_ids:
            owner.reconcile(Settlement(h.operation_id, "failed", "no request reached fixture"))
        assert dispatcher.close(2).closed
        assert owner.close(2).closed


@pytest.mark.parametrize("terminal", [True, False])
def test_stream_with_invalid_tool_call_only_settles_after_terminal_response(terminal):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")

    def respond(req):
        choice = {
            "index": 0,
            "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]},
            "finish_reason": "tool_calls" if terminal else None,
        }
        chunk = {
            "id": "id",
            "model": "model",
            "object": "chat.completion.chunk",
            "created": 0,
            "choices": [choice],
        }
        body = "data: " + json.dumps(chunk) + "\n\n"
        if terminal:
            body += "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    raw = OpenAICompatibleGenerationBackend(
        base_url="http://example.invalid/v1",
        max_retries=0,
        stream=True,
        client_factory=lambda **options: openai.OpenAI(**options, http_client=client),
    )
    owner = ResourceOwner({"policy": ResourceLimits(1, 1)})
    dispatcher = GenerationDispatcher(raw, owner=owner, resource="policy", owns_backend=True)
    h = dispatcher.submit(request("stream"))
    try:
        message = "incomplete streamed tool call" if terminal else "before a terminal finish reason"
        with pytest.raises(GenerationError, match=message):
            h.result_blocking(2)
        if terminal:
            assert h.settlement_blocking(2).outcome == "failed"
        else:
            until(lambda: owner.snapshot()[0].unknown_operation_ids == (h.operation_id,))
            assert not h.settlement_done
    finally:
        if owner.snapshot()[0].unknown_operation_ids:
            owner.reconcile(Settlement(h.operation_id, "failed", "fixture ended"))
        assert dispatcher.close(2).closed
        assert owner.close(2).closed
