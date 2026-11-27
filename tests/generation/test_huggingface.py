"""CPU generation and batching contracts preserved from the Apollo provider."""

from __future__ import annotations

import asyncio
import contextlib
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("torch")

from alphacore.generation.huggingface import GenerationOutput, HFServerActor, _Req


def _mock_actor(response_length=64, eos=99):
    """Stand-in self for HFServerActor._normalize_sp (unbound call; no model loaded)."""
    actor = MagicMock()
    actor.response_length = response_length
    actor.model.config.eos_token_id = eos
    return actor


def test_normalize_sp_defaults():
    sp = HFServerActor._normalize_sp(_mock_actor(), None, {})
    assert sp == {
        "temperature": 1.0,
        "top_p": 1.0,
        "top_k": -1,
        "max_tokens": 64,
        "do_sample": True,
        "eos": 99,
        "pad": 99,
    }


def test_normalize_sp_temperature_zero_is_greedy():
    sp = HFServerActor._normalize_sp(_mock_actor(), {"temperature": 0}, {})
    assert sp["do_sample"] is False  # temperature==0 → greedy


def test_normalize_sp_max_tokens_and_eos_pad_override():
    sp = HFServerActor._normalize_sp(
        _mock_actor(), {"max_tokens": 10, "eos_token_id": 5, "pad_token_id": 7}, {}
    )
    assert sp["max_tokens"] == 10 and sp["eos"] == 5 and sp["pad"] == 7


def test_normalize_sp_pad_token_id_zero_is_preserved():
    # 0 is a legitimate pad id; the `is not None` chain (not `or`) must keep it.
    sp = HFServerActor._normalize_sp(_mock_actor(), {"pad_token_id": 0, "eos_token_id": 5}, {})
    assert sp["pad"] == 0


def test_generate_sync_slices_response_at_max_p_not_prompt_len():
    """Right-pad -> generate appends new tokens at position ``max_p`` for EVERY row, so the
    response lives at ``seqs[i][max_p:]``. The old ``row[prompt_len:prompt_len+max_tokens]`` slice
    grabbed ``(max_p-prompt_len)`` pad tokens (== eos by default) for any shorter prompt, silently
    degrading training. Verified here with a mock ``model.generate`` returning a crafted
    sequences tensor (no real model / GPU)."""
    import torch

    actor = HFServerActor.__new__(HFServerActor)  # skip __init__ (no model load)
    actor.model = MagicMock()
    actor.model.get_input_embeddings.return_value.weight.device = torch.device("cpu")

    # req0 prompt_len=2, req1 prompt_len=4 -> max_p=4, gen=3, pad_id=0; generated
    # sentinels 100/101/102.
    seqs = torch.tensor(
        [
            [10, 20, 0, 0, 100, 101, 102],  # req0: 2 pad tokens, then 3 generated
            [10, 20, 30, 40, 100, 101, 102],  # req1: no pad, then 3 generated
        ]
    )
    fake_out = MagicMock()
    fake_out.sequences = seqs
    actor.model.generate.return_value = fake_out

    sp = {
        "temperature": 0.0,
        "top_p": 1.0,
        "top_k": 50,
        "max_tokens": 3,
        "do_sample": False,
        "eos": 99,
        "pad": 0,
    }
    batch = [
        _Req(request_id="0", prompt_ids=[10, 20], sp=sp, prompt_len=2, future=None),
        _Req(request_id="1", prompt_ids=[10, 20, 30, 40], sp=sp, prompt_len=4, future=None),
    ]
    results = actor._generate_sync(batch)
    # Both responses must be exactly the 3 generated sentinels — req0 must NOT be prefixed by pad.
    assert results[0].token_ids == [100, 101, 102], (
        "req0 response grabbed pad tokens (the old prompt_len-slice bug)"
    )
    assert results[1].token_ids == [100, 101, 102]


def test_generate_sync_trims_pad_tail_at_first_eos():
    """Teeth-check: HF pads early-stopped rows to max_new_tokens, so a fixed-width
    slice returns [tok, eos, pad, pad, ...]; verl then builds an all-ones response_mask, so the pad
    tail would contaminate loss/reward/length. _generate_sync must trim each row at its first EOS
    (incl. EOS) and report stop_reason. Without the trim, results[0].token_ids == [50, 99, 0, 0, 0]
    (pads) and the assertion fails."""
    import torch

    from alphacore.generation.huggingface import _first_eos_index

    # _first_eos_index: int eos, list eos, None.
    assert _first_eos_index([50, 99, 0, 0], 99) == 1
    assert _first_eos_index([50, 2, 3, 4], [2, 3]) == 1  # first of the multi-eos set
    assert _first_eos_index([50, 51, 52], 99) is None  # no eos -> None
    assert _first_eos_index([50, 51], None) is None  # eos disabled

    actor = HFServerActor.__new__(HFServerActor)  # skip __init__ (no model load)
    actor.model = MagicMock()
    actor.model.get_input_embeddings.return_value.weight.device = torch.device("cpu")
    # max_p=2, max_tokens=5, eos=99, pad=0.
    #   row0: [prompt, prompt, 50, 99, 0, 0, 0] -> early EOS at resp idx 1
    #   -> [50, 99], pads trimmed
    #   row1: [prompt, prompt, 50, 51, 52, 53, 54] -> no eos -> full 5 tokens, stop=length
    seqs = torch.tensor(
        [
            [7, 7, 50, 99, 0, 0, 0],
            [7, 7, 50, 51, 52, 53, 54],
        ]
    )
    fake_out = MagicMock()
    fake_out.sequences = seqs
    actor.model.generate.return_value = fake_out
    sp = {
        "temperature": 0.0,
        "top_p": 1.0,
        "top_k": 50,
        "max_tokens": 5,
        "do_sample": False,
        "eos": 99,
        "pad": 0,
    }
    batch = [
        _Req(request_id="0", prompt_ids=[7, 7], sp=sp, prompt_len=2, future=None),
        _Req(request_id="1", prompt_ids=[7, 7], sp=sp, prompt_len=2, future=None),
    ]
    results = actor._generate_sync(batch)
    assert results[0].token_ids == [50, 99], (
        f"early-EOS row not trimmed at EOS: {results[0].token_ids}"
    )
    assert results[0].stop_reason == "eos"
    assert results[1].token_ids == [50, 51, 52, 53, 54], "full-length row should be untrimmed"
    assert results[1].stop_reason == "length"


def test_bucket_key_distinguishes_different_sampling_params():
    base = {
        "do_sample": True,
        "temperature": 0.7,
        "top_p": 0.9,
        "top_k": 50,
        "eos": 1,
        "pad": 0,
        "max_tokens": 16,
    }
    k0 = HFServerActor._bucket_key(base)
    assert HFServerActor._bucket_key(dict(base)) == k0  # identical -> same bucket
    assert HFServerActor._bucket_key({**base, "temperature": 0.8}) != k0  # diff temp -> diff bucket
    assert HFServerActor._bucket_key({**base, "top_p": 0.95}) != k0  # diff top_p -> diff bucket
    assert (
        HFServerActor._bucket_key({**base, "max_tokens": 8}) != k0
    )  # diff max_tokens -> diff bucket
    assert (
        HFServerActor._bucket_key({**base, "do_sample": False}) != k0
    )  # diff do_sample -> diff bucket


def test_bucket_key_handles_list_valued_eos_without_crashing():
    # HF configs with multiple eos tokens give eos_token_id as a LIST (e.g. some Qwen/Gemma).
    # A list inside the tuple key is unhashable -> TypeError swallowed by the scheduler -> every
    # future unresolved -> rollout deadlock. _bucket_key must coerce list/tuple -> tuple.
    base = {
        "do_sample": True,
        "temperature": 0.7,
        "top_p": 0.9,
        "top_k": 50,
        "pad": 0,
        "max_tokens": 16,
    }
    sp = {**base, "eos": [1, 2]}
    k0 = HFServerActor._bucket_key(sp)
    hash(k0)  # must not raise TypeError: unhashable type: 'list'
    assert HFServerActor._bucket_key({**base, "eos": [1, 2]}) == k0  # same eos set -> same
    assert HFServerActor._bucket_key({**base, "eos": [3, 4]}) != k0  # diff eos set -> diff
    assert HFServerActor._bucket_key({**base, "eos": 1}) != k0  # scalar != list


def test_normalize_sp_eos_token_id_zero_is_preserved():
    sp = HFServerActor._normalize_sp(_mock_actor(), {"eos_token_id": 0}, {})
    assert sp["eos"] == 0  # 0 is a legitimate eos id; the `is not None` chain keeps it


def test_normalize_sp_max_tokens_zero_falls_through():
    # max_tokens=0 is NOT a valid generation length (transformers raises on max_new_tokens<=0),
    # so it is treated as unset and falls through to response_length (default 64) — unlike
    # eos/pad where 0 is a legitimate token id.
    sp = HFServerActor._normalize_sp(_mock_actor(), {"max_tokens": 0}, {})
    assert sp["max_tokens"] == 64  # falls through to _mock_actor's response_length


def test_generate_sync_left_pads_prompts():
    """Prompts are LEFT-padded (real prompt right-aligned) so decoder generation conditions on
    the real prompt, not pad tokens (HF recommends padding_side='left'; for the conv arch a
    right-pad would put pad tokens in the first generated position's receptive field)."""
    import torch

    actor = HFServerActor.__new__(HFServerActor)
    actor.model = MagicMock()
    actor.model.get_input_embeddings.return_value.weight.device = torch.device("cpu")
    fake_out = MagicMock()
    fake_out.sequences = torch.zeros((2, 7), dtype=torch.long)
    actor.model.generate.return_value = fake_out

    sp = {
        "temperature": 0.0,
        "top_p": 1.0,
        "top_k": 50,
        "max_tokens": 3,
        "do_sample": False,
        "eos": 99,
        "pad": 0,
    }
    batch = [
        _Req(request_id="0", prompt_ids=[10, 20], sp=sp, prompt_len=2, future=None),  # short
        _Req(request_id="1", prompt_ids=[10, 20, 30, 40], sp=sp, prompt_len=4, future=None),  # long
    ]
    actor._generate_sync(batch)
    called = actor.model.generate.call_args.kwargs
    # max_p = 4. req0 (prompt_len 2) left-padded -> [pad, pad, 10, 20]; req1 -> [10,20,30,40]
    assert called["input_ids"][0].tolist() == [0, 0, 10, 20]
    assert called["input_ids"][1].tolist() == [10, 20, 30, 40]
    assert called["attention_mask"][0].tolist() == [0, 0, 1, 1]
    assert called["attention_mask"][1].tolist() == [1, 1, 1, 1]


def test_scheduler_loop_fails_futures_on_bucketing_error():
    """Teeth-check: _bucket_key coerces only list/tuple eos|pad to tuple — a dict
    value is still unhashable, so ``buckets.setdefault(_bucket_key(sp), [])`` throws TypeError. The
    broad ``except Exception: continue`` used to leave the dequeued request's future UNRESOLVED
    forever (verl's ``await fut`` hangs the rollout silently). The fix sets the exception on every
    collected future in the except branch. Without the fix, ``fut`` never resolves and this test's
    done-assertion fails after the poll window (instead of hanging forever)."""

    async def run():
        loop = asyncio.get_running_loop()
        # SimpleNamespace stand-in: _scheduler_loop only touches these attrs before _run_batch
        # (which is never reached — bucketing throws first). No model load.
        actor = SimpleNamespace(
            max_batch_size=8,
            max_wait_ms=5.0,
            _updating=False,
            _updating_deadline=0.0,
            _in_flight=set(),
            _queue=asyncio.Queue(),
            _bucket_key=HFServerActor._bucket_key,  # real: returns a tuple containing the dict
        )
        fut = loop.create_future()
        # dict eos -> the key tuple contains a dict -> unhashable -> TypeError at setdefault.
        bad_sp = {
            "do_sample": True,
            "temperature": 1.0,
            "top_p": 1.0,
            "top_k": -1,
            "eos": {"x": 1},
            "pad": 0,
            "max_tokens": 4,
        }
        await actor._queue.put(_Req("r1", [1, 2], bad_sp, 2, fut))
        task = asyncio.ensure_future(HFServerActor._scheduler_loop(actor))
        try:
            for _ in range(200):  # poll up to ~2s
                if fut.done():
                    break
                await asyncio.sleep(0.01)
            assert fut.done(), "future left unresolved — dead-future regression"
            assert fut.exception() is not None, "expected set_exception, not set_result"
            assert isinstance(fut.exception(), TypeError), (
                f"expected TypeError from bucketing, got {type(fut.exception())}"
            )
            assert not actor._in_flight, "in-flight request should be discarded in the except"
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    asyncio.run(run())


def test_load_checked_raises_when_no_param_names_match():
    """Teeth-check: an actor/server param-name drift (easy with trust_remote_code arches)
    must FAIL the push — silently, rollout would serve the initial weights forever while
    training moves on."""
    import torch

    from alphacore.generation.huggingface import _load_checked

    model = torch.nn.Linear(4, 4)
    with pytest.raises(RuntimeError, match="ZERO"):
        _load_checked(model, {"totally.wrong.name": torch.zeros(4, 4)})


def test_load_checked_warns_on_unexpected_keys_but_loads_matches(caplog):
    """Partial mismatch (some keys valid, some unknown) warns naming the unknowns and
    still loads the valid ones — chunked pushes legitimately carry partial dicts."""
    import torch

    from alphacore.generation.huggingface import _load_checked

    model = torch.nn.Linear(4, 4)
    with caplog.at_level("WARNING"):
        _load_checked(model, {"weight": torch.ones(4, 4), "stray.key": torch.zeros(1)})
    assert "stray.key" in caplog.text
    assert torch.equal(model.weight, torch.ones(4, 4))


def test_scheduler_holds_requests_arriving_during_weight_update():
    """Regression: the update pause used to be checked only at loop top, so a request
    put() while the scheduler was parked in queue.get() (or one collected as the bracket
    opened) bypassed it and ran a batch on half-old/half-new weights mid-push. The tick
    must requeue and hold; on bracket close the request runs."""
    import time as _time

    good_sp = {
        "do_sample": True,
        "temperature": 1.0,
        "top_p": 1.0,
        "top_k": -1,
        "eos": 1,
        "pad": 0,
        "max_tokens": 4,
    }

    async def run():
        loop = asyncio.get_running_loop()
        ran = []

        async def fake_run_batch(batch, _loop):
            ran.append([r.request_id for r in batch])
            for r in batch:
                r.future.set_result("done")

        actor = SimpleNamespace(
            max_batch_size=8,
            max_wait_ms=5.0,
            _updating=False,
            _updating_deadline=0.0,
            _in_flight=set(),
            _queue=asyncio.Queue(),
            _bucket_key=HFServerActor._bucket_key,
            _run_batch=fake_run_batch,
        )
        task = asyncio.ensure_future(HFServerActor._scheduler_loop(actor))
        try:
            await asyncio.sleep(0.05)  # let the loop park in queue.get()
            actor._updating = True
            actor._updating_deadline = _time.monotonic() + 30
            fut = loop.create_future()
            await actor._queue.put(_Req("r1", [1, 2], dict(good_sp), 2, fut))
            await asyncio.sleep(0.25)
            assert ran == [], f"batch ran mid-update: {ran}"
            assert not fut.done(), "future resolved from a mid-update batch"

            actor._updating = False  # bracket closes
            for _ in range(200):
                if fut.done():
                    break
                await asyncio.sleep(0.01)
            assert fut.done(), "request never ran after the update finished"
            assert ran == [["r1"]]
        finally:
            task.cancel()

    asyncio.run(run())


def test_scheduler_holds_later_buckets_when_update_opens_mid_tick():
    """Regression: the update bracket opening while bucket 1's generate ran let bucket 2
    take the gen lock after a partial chunk load — a batch on torn weights. Buckets not yet
    run when the flag is observed must be requeued and held until the bracket closes."""
    import time as _time

    base_sp = {
        "do_sample": True,
        "temperature": 1.0,
        "top_p": 1.0,
        "top_k": -1,
        "eos": 1,
        "pad": 0,
    }

    async def run():
        loop = asyncio.get_running_loop()
        ran = []

        async def fake_run_batch(bucket, _loop):
            for r in bucket:
                r.future.set_result("done")
            ran.append([r.request_id for r in bucket])
            if len(ran) == 1:  # the update bracket opens DURING bucket 1
                actor._updating = True
                actor._updating_deadline = _time.monotonic() + 30

        actor = SimpleNamespace(
            max_batch_size=8,
            max_wait_ms=5.0,
            _updating=False,
            _updating_deadline=0.0,
            _in_flight=set(),
            _queue=asyncio.Queue(),
            _bucket_key=HFServerActor._bucket_key,
            _run_batch=fake_run_batch,
        )
        task = asyncio.ensure_future(HFServerActor._scheduler_loop(actor))
        try:
            fut_a, fut_b = loop.create_future(), loop.create_future()
            await actor._queue.put(_Req("a", [1], {**base_sp, "max_tokens": 4}, 1, fut_a))
            await actor._queue.put(_Req("b", [2], {**base_sp, "max_tokens": 8}, 1, fut_b))
            for _ in range(200):
                if fut_a.done():
                    break
                await asyncio.sleep(0.01)
            assert fut_a.done(), "first bucket never ran"
            await asyncio.sleep(0.25)
            assert not fut_b.done(), f"second bucket ran mid-update: {ran}"
            assert all("b" not in b for b in ran)

            actor._updating = False  # bracket closes
            for _ in range(200):
                if fut_b.done():
                    break
                await asyncio.sleep(0.01)
            assert fut_b.done(), "held bucket never ran after the update finished"
            assert ["b"] in ran
        finally:
            task.cancel()

    asyncio.run(run())


@pytest.mark.parametrize("cancellation", ["queued", "running", "collected_later_bucket"])
def test_cancelled_generation_does_not_abort_reused_request_id(cancellation):
    async def run():
        loop = asyncio.get_running_loop()
        first_running = asyncio.Event()
        release_first = Event()
        prompts_generated = []

        def generate_sync(batch):
            outputs = []
            for request in batch:
                prompts_generated.append(request.prompt_ids)
                if request.prompt_ids == [1]:
                    loop.call_soon_threadsafe(first_running.set)
                    if not release_first.wait(5):
                        raise TimeoutError("test did not release the first batch")
                outputs.append(GenerationOutput(request.prompt_ids, "length"))
            return outputs

        actor = HFServerActor.__new__(HFServerActor)
        actor.model = SimpleNamespace(config=SimpleNamespace(eos_token_id=None))
        actor.response_length = 8
        later_bucket = cancellation == "collected_later_bucket"
        actor.max_batch_size = 2 if later_bucket else 1
        actor.max_wait_ms = 500 if later_bucket else 0
        actor._queue = asyncio.Queue()
        actor._gen_lock = asyncio.Lock()
        actor._in_flight = set()
        actor._updating = False
        actor._updating_deadline = 0.0
        actor._scheduler_task = None
        actor._generate_sync = generate_sync

        async def generate(token):
            return await actor.generate(
                "reused-id", prompt_ids=[token], sampling_params={"max_tokens": token}
            )

        with ThreadPoolExecutor(max_workers=1) as executor:
            actor._exec = executor
            if cancellation == "queued":
                await actor.set_updating(True)
            first = asyncio.create_task(generate(1))
            collected = asyncio.create_task(generate(3)) if later_bucket else None
            try:
                if cancellation != "queued":
                    await asyncio.wait_for(first_running.wait(), timeout=2)
                    if later_bucket:
                        assert len(actor._in_flight) == 2
                    await actor.abort_all_requests()
                    await actor.resume_generation()
                    retry = asyncio.create_task(generate(2))
                    await asyncio.sleep(0)
                    assert actor._queue.qsize() == 1
                    release_first.set()
                else:
                    await asyncio.sleep(0)
                    assert actor._queue.qsize() == 1
                    first.cancel()
                    retry = asyncio.create_task(generate(2))
                    await actor.set_updating(False)

                assert await asyncio.wait_for(first, timeout=2) == GenerationOutput([], "aborted")
                if collected is not None:
                    assert await asyncio.wait_for(collected, timeout=2) == GenerationOutput(
                        [], "aborted"
                    )
                assert await asyncio.wait_for(retry, timeout=2) == GenerationOutput([2], "length")
                assert prompts_generated == ([[2]] if cancellation == "queued" else [[1], [2]])
                assert not actor._in_flight
            finally:
                release_first.set()
                actor._scheduler_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await actor._scheduler_task

    asyncio.run(run())


def test_real_cpu_model_batched_generation_and_weight_reload(tmp_path):
    """Use local model bytes and real Transformers forwards, without network or a GPU."""
    import torch
    from transformers import GPT2Config, GPT2LMHeadModel

    torch.set_num_threads(1)
    config = GPT2Config(
        vocab_size=32,
        n_positions=32,
        n_embd=16,
        n_layer=1,
        n_head=2,
        bos_token_id=1,
        eos_token_id=None,
        pad_token_id=0,
    )
    torch.manual_seed(11)
    original = GPT2LMHeadModel(config).eval()
    original.save_pretrained(tmp_path)
    actor = HFServerActor(
        str(tmp_path), trust_remote_code=False, dtype="float32", device="cpu", max_wait_ms=1
    )
    prompts = [[1, 4], [1, 9, 3, 8]]
    sampling = {"temperature": 0, "max_tokens": 4, "pad_token_id": 0}

    def expected(model, prompt):
        inputs = torch.tensor([prompt])
        with torch.no_grad():
            tokens = model.generate(
                inputs,
                attention_mask=torch.ones_like(inputs),
                do_sample=False,
                max_new_tokens=4,
                pad_token_id=0,
                eos_token_id=None,
            )
        return tokens[0, len(prompt) :].tolist()

    async def run():
        try:
            outputs = await asyncio.gather(
                *(
                    actor.generate(str(i), prompt_ids=p, sampling_params=sampling)
                    for i, p in enumerate(prompts)
                )
            )
            before = [expected(original, p) for p in prompts]
            assert [out.token_ids for out in outputs] == before
            assert all(out.stop_reason == "length" for out in outputs)
            assert actor.model.get_input_embeddings().weight.device.type == "cpu"
            assert actor.model.get_input_embeddings().weight.dtype == torch.float32

            torch.manual_seed(29)
            updated = GPT2LMHeadModel(config).eval()
            await actor.set_updating(True)
            state = updated.state_dict()
            names = list(state)
            midpoint = len(names) // 2
            await actor.load_weights({name: state[name] for name in names[:midpoint]})
            await actor.load_weights(
                {name: state[name] for name in names[midpoint:]}, global_steps=7
            )
            await actor.set_updating(False)
            after = await asyncio.gather(
                *(
                    actor.generate(f"updated-{i}", prompt_ids=p, sampling_params=sampling)
                    for i, p in enumerate(prompts)
                )
            )
            assert actor.global_steps == 7
            assert all(torch.equal(actor.model.state_dict()[k], v) for k, v in state.items())
            assert [out.token_ids for out in after] == [expected(updated, p) for p in prompts]
            assert [out.token_ids for out in after] != before
        finally:
            # All generation futures have completed before stopping this local actor.
            actor._scheduler_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await actor._scheduler_task
            actor._exec.shutdown(wait=True)

    asyncio.run(run())
