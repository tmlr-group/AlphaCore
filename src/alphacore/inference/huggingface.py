"""Optional Hugging Face generation, batching and synchronized weight loading.

This mechanism has no trainer, rollout policy or distributed-runtime dependency.
Callers own placement and transport; generation returns a neutral token record.
Torch and Transformers are imported only when loading or executing a model.
"""

from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class GenerationOutput:
    token_ids: list[int]
    stop_reason: str


@dataclass
class _Req:
    """One in-flight request in the batching queue."""

    request_id: str
    prompt_ids: list
    sp: dict  # normalized sampling params (temperature/top_p/top_k/max_tokens/do_sample/eos/pad)
    prompt_len: int
    future: Any  # asyncio.Future resolving to GenerationOutput


def _first_eos_index(tokens, eos_ids):
    """Index of the first EOS token in ``tokens`` (inclusive stop), or ``None``.

    ``eos_ids`` may be an int, a list/tuple of ints (HF configs with multiple eos tokens,
    e.g. some Qwen/Gemma), or ``None`` (no eos configured -> never stops on eos). Used by
    ``_generate_sync`` to trim each generated row at its first EOS so HF's per-row pad tail
    does not leak into the response."""
    if eos_ids is None:
        return None
    if isinstance(eos_ids, (list, tuple)):
        eos_set = set(eos_ids)
        for i, t in enumerate(tokens):
            if t in eos_set:
                return i
    else:
        for i, t in enumerate(tokens):
            if t == eos_ids:
                return i
    return None


# A weight update pauses generation for at most this long before the server resumes on its
# own: a pusher that died between set_updating(True) and set_updating(False) must not freeze
# rollout forever. Late resume is recoverable; a stuck server is not.
_UPDATE_PAUSE_TIMEOUT_S = 300.0


def _load_checked(model, state_dict) -> None:
    """``load_state_dict(strict=False)`` with name mismatches made visible.

    strict=False is required — chunked pushes carry partial dicts, and the server model holds
    buffers no push includes. But a FULLY unmatched dict means the actor's param names and the
    HF server's have drifted apart (easy with trust_remote_code custom arches): silently, the
    server would keep serving the initial weights while training moves on — RL that "runs"
    while the rollout policy never tracks the actor. Zero matches therefore raise; partially
    unexpected keys warn, naming a sample.
    """
    model_keys = {n for n, _ in model.named_parameters()} | {n for n, _ in model.named_buffers()}
    incoming = set(state_dict)
    unexpected = sorted(incoming - model_keys)
    if unexpected:
        logger.warning(
            "weight push carries %d keys the model does not define (first: %s); "
            "check the actor/server param naming.",
            len(unexpected),
            unexpected[:5],
        )
    if not (incoming & model_keys):
        raise RuntimeError(
            f"weight push matched ZERO of the model's {len(model_keys)} params "
            f"({len(incoming)} incoming, first: {sorted(incoming)[:5]}): the actor and the "
            "HF server model disagree on parameter names, so rollout would never see updates."
        )
    model.load_state_dict(state_dict, strict=False)


# --------------------------------------------------------------------------- #
# Standalone HF model server; callers choose placement and RPC transport.
# --------------------------------------------------------------------------- #
class HFServerActor:
    """Load an HF model and serve batched generation plus synchronized weight loading.

    Stage 2: ``generate`` enqueues the request and awaits a future; a background scheduler drains
    the queue, pads up to ``max_batch_size`` requests (or within ``max_wait_ms``) into ONE
    ``model.generate(batch)`` run in a dedicated worker thread (so the event loop isn't blocked),
    and resolves each future. For conv LMs (no KV cache) this collapses N×T forwards → ~T.
    Stage 3: if ``device_map`` is set, the model is sharded across GPUs via HF native device_map
    (pipeline model parallel); weight-push remaps each IPC handle to its param's actual device.
    """

    def __init__(
        self,
        model_path,
        trust_remote_code=True,
        dtype="bfloat16",
        attn_implementation="eager",
        response_length=256,
        max_batch_size=16,
        max_wait_ms=5.0,
        device_map=None,
        device=None,
    ):
        import torch
        from transformers import AutoModelForCausalLM

        torch_dtype = {
            "bfloat16": torch.bfloat16,
            "float16": torch.float16,
            "float32": torch.float32,
        }.get(dtype, torch.bfloat16)
        if device_map in (None, False):
            # Fast path: single GPU, no pipeline bubble (default for small models). Pin to a
            # SPECIFIC GPU when `device` is given: without the pin every replica's
            # server lands on cuda:0 — RAY_EXPERIMENTAL_NOSET_CUDA_VISIBLE_DEVICES lets the actor
            # see all GPUs and .cuda() defaults to cuda:0.
            self.model = AutoModelForCausalLM.from_pretrained(
                model_path,
                trust_remote_code=trust_remote_code,
                dtype=torch_dtype,
                attn_implementation=attn_implementation,
            )
            tgt = (
                device
                if isinstance(device, str) and not device.isdecimal()
                else f"cuda:{int(device)}"
                if device is not None
                else "cuda"
            )
            self.model = self.model.to(tgt).eval()
        else:
            # Stage 3: HF native device_map (pipeline model parallel) across visible GPUs.
            dm = "auto" if device_map is True else device_map
            self.model = AutoModelForCausalLM.from_pretrained(
                model_path,
                trust_remote_code=trust_remote_code,
                dtype=torch_dtype,
                attn_implementation=attn_implementation,
                device_map=dm,
            ).eval()
        # name -> cuda device index, fixed at load. Stage 3 per-param weight-push remap (a[6]).
        self._param_device = {n: p.device.index for n, p in self.model.named_parameters()}

        self.response_length = int(response_length)
        self.global_steps = 0
        # Stage 2 batching state
        self.max_batch_size = int(max_batch_size)
        self.max_wait_ms = float(max_wait_ms)
        self._queue: asyncio.Queue = asyncio.Queue()
        self._gen_lock = asyncio.Lock()  # serialize model.generate vs load_state_dict
        self._aborted: set = set()
        self._in_flight: set = set()  # request IDs currently in a running _run_batch
        self._updating = False  # weight update in flight: scheduler pauses dequeuing
        self._updating_deadline = 0.0
        self._exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hf-gen")
        self._scheduler_task = None
        logger.info(
            "HFServerActor loaded %s (resp_len=%d, max_batch=%d, max_wait_ms=%.1f, device_map=%s)",
            model_path,
            self.response_length,
            self.max_batch_size,
            self.max_wait_ms,
            device_map,
        )

    # ---- sampling-param normalization (shared by generate + scheduler) ----
    def _normalize_sp(self, sampling_params, kwargs):
        sp = sampling_params or {}
        temperature = float(sp.get("temperature", 1.0))
        top_p = float(sp.get("top_p", 1.0))
        top_k = int(sp.get("top_k", -1))
        # max_tokens=0 is NOT a valid generation length (transformers raises on
        # max_new_tokens<=0), so treat 0/falsy as unset and fall through to response_length —
        # this differs from eos/pad below, where 0 IS a legitimate token id (those use
        # `is not None`). max_tokens=0 must fall through, not be preserved, or
        # GenerationConfig(max_new_tokens=0) crashes generate.
        max_tokens = (
            sp.get("max_tokens")
            or sp.get("max_new_tokens")
            or sp.get("response_length")
            or self.response_length
        )
        do_sample = temperature > 0
        # `is not None` (not `or`): an explicit eos_token_id of 0 must be preserved.
        eos = sp.get("eos_token_id")
        if eos is None:
            eos = kwargs.get("eos_token_id")
        if eos is None:
            eos = getattr(self.model.config, "eos_token_id", None)
        # `is not None` (not `or`): an explicit pad_token_id of 0 must be preserved — `0 or eos`
        # would wrongly fall through to eos. (pinned by
        # test_normalize_sp_pad_token_id_zero_is_preserved)
        pad = sp.get("pad_token_id")
        if pad is None:
            pad = kwargs.get("pad_token_id")
        if pad is None:
            pad = eos
        return {
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "max_tokens": int(max_tokens),
            "do_sample": do_sample,
            "eos": eos,
            "pad": pad,
        }

    def _ensure_scheduler(self):
        # Lazy start: the owner event loop is running by the first generate() call but may
        # not be the current loop at __init__ time.
        if self._scheduler_task is None:
            loop = asyncio.get_running_loop()
            self._scheduler_task = loop.create_task(self._scheduler_loop())

    async def generate(
        self,
        request_id,
        *,
        prompt_ids,
        sampling_params,
        image_data=None,
        video_data=None,
        audio_data=None,
        mm_processor_kwargs=None,
        priority=0,
        **kwargs,
    ):
        self._ensure_scheduler()
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        sp = self._normalize_sp(sampling_params, kwargs)
        req = _Req(
            request_id=str(request_id),
            prompt_ids=list(prompt_ids),
            sp=sp,
            prompt_len=len(prompt_ids),
            future=fut,
        )
        await self._queue.put(req)
        try:
            return await fut
        except asyncio.CancelledError:
            self._aborted.add(str(request_id))
            return GenerationOutput(token_ids=[], stop_reason="aborted")

    async def _scheduler_loop(self):
        loop = asyncio.get_running_loop()
        while True:
            # A multi-chunk weight update is in flight: hold off dequeuing (the pre-_run_batch
            # recheck below is the definitive gate; this one avoids dequeue/requeue churn).
            # Requests stay queued (they are NOT aborted). A deadline guards against a pusher
            # that died between set_updating(True/False).
            if self._updating:
                if time.monotonic() > self._updating_deadline:
                    logger.error(
                        "weight-update pause exceeded %.0fs — resuming generation; "
                        "a pusher likely died mid-update",
                        _UPDATE_PAUSE_TIMEOUT_S,
                    )
                    self._updating = False
                else:
                    await asyncio.sleep(0.002)
                    continue
            # Requests collected this tick. None until the first dequeue succeeds; tracked so the
            # except branch can fail out any requests it holds — otherwise a throw between dequeue
            # and _run_batch leaves their futures UNRESOLVED forever.
            batch = None
            try:
                first = await self._queue.get()
                self._in_flight.add(first.request_id)
                batch = [first]
                # loop.time() is SECONDS, so convert ms->s: a bare `+ max_wait_ms`
                # made the default 5.0 wait 5 SECONDS to fill a batch, not 5 ms.
                deadline = loop.time() + self.max_wait_ms / 1000.0
                # Greedily collect more up to max_batch_size OR max_wait_ms.
                while len(batch) < self.max_batch_size:
                    timeout = max(0.0, deadline - loop.time())
                    if timeout <= 0:
                        break
                    try:
                        r = await asyncio.wait_for(self._queue.get(), timeout=timeout)
                        batch.append(r)
                        self._in_flight.add(r.request_id)
                    except asyncio.TimeoutError:
                        break
                # Drop anything aborted while queued/collecting; resolve + untrack them. (Tracking
                # from DEQUEUE closes the window where abort during batch
                # collection missed the dequeued-but-not-yet-running requests.)
                kept = []
                for r in batch:
                    if r.request_id in self._aborted:
                        if not r.future.done():
                            r.future.set_result(
                                GenerationOutput(token_ids=[], stop_reason="aborted")
                            )
                        self._in_flight.discard(r.request_id)
                    else:
                        kept.append(r)
                batch = kept
                if not batch:
                    continue

                def requeue(reqs):
                    """Return requests to the queue (not aborted, not held locally) so abort's
                    get_nowait drain can still reach them and the pause can re-examine them."""
                    for r in reqs:
                        self._queue.put_nowait(r)
                        self._in_flight.discard(r.request_id)

                # A weight-update bracket may have opened while this tick was parked in
                # queue.get() or collecting — the loop-top check cannot see those. Running now
                # would batch on half-updated weights, so requeue the whole tick and wait.
                if self._updating:
                    requeue(batch)
                    await asyncio.sleep(0.002)
                    continue
                # Bucket by the FULL sampling-param signature (not just do_sample) so every request
                # in a bucket shares ONE GenerationConfig. Otherwise batch[0]'s
                # temp/top_p/top_k/eos/pad/max_tokens silently override the others.
                buckets = {}
                for r in batch:
                    buckets.setdefault(self._bucket_key(r.sp), []).append(r)
                pending = list(buckets.values())
                for i, bucket in enumerate(pending):
                    # Same window BETWEEN buckets: bucket i-1's generate released the gen lock,
                    # a chunk may have loaded, and bucket i would run on torn weights.
                    if self._updating:
                        for b in pending[i:]:
                            requeue(b)
                        await asyncio.sleep(0.002)
                        break
                    await self._run_batch(bucket, loop)
            except Exception as e:
                logger.exception("HFServerActor scheduler tick failed; failing collected requests")
                # If the tick failed AFTER collecting requests but BEFORE _run_batch resolved them
                # — e.g. _bucket_key raised on an unhashable eos/pad (only list/tuple are coerced,
                # so a dict/set value still throws at buckets.setdefault) — their futures would stay
                # UNRESOLVED forever and verl's ``await fut`` would hang the rollout silently.
                # (_run_batch handles its OWN failures with set_exception; this closes the pre-batch
                # window.) Fail them out so the client sees the error instead of an infinite hang.
                if batch is not None:
                    for r in batch:
                        if not r.future.done():
                            r.future.set_exception(e)
                        self._in_flight.discard(r.request_id)
                continue

    async def _run_batch(self, batch, loop):
        # _in_flight is populated at DEQUEUE in _scheduler_loop (so abort catches the batch during
        # the collection window too); here we just run, resolve, and untrack.
        try:
            try:
                async with self._gen_lock:
                    outs = await loop.run_in_executor(self._exec, self._generate_sync, batch)
            except Exception as e:
                logger.exception("HFServerActor batch generate failed")
                for r in batch:
                    if not r.future.done():
                        r.future.set_exception(e)
                return
            for req, out in zip(batch, outs, strict=True):
                if req.request_id in self._aborted:
                    if not req.future.done():
                        req.future.set_result(GenerationOutput(token_ids=[], stop_reason="aborted"))
                elif not req.future.done():
                    req.future.set_result(out)
        finally:
            for r in batch:
                self._in_flight.discard(r.request_id)

    @staticmethod
    def _bucket_key(sp):
        """Sampling-param signature for Stage-2 batching: requests sharing a key share ONE
        GenerationConfig. Keying on the full signature (not just do_sample) prevents batch[0]'s
        temp/top_p/top_k/eos/pad/max_tokens from silently overriding the others.

        eos/pad may be a Python list (HF configs with multiple eos tokens, e.g. some Qwen/Gemma) —
        coerce list/tuple values to tuple so the key stays HASHABLE (a list in the tuple raised
        TypeError in ``setdefault``, which the scheduler's broad ``except`` swallowed, leaving
        every future unresolved -> rollout deadlock)."""

        def _h(v):
            return tuple(v) if isinstance(v, (list, tuple)) else v

        return (
            sp["do_sample"],
            sp["temperature"],
            sp["top_p"],
            sp["top_k"],
            _h(sp["eos"]),
            _h(sp["pad"]),
            sp["max_tokens"],
        )

    def _generate_sync(self, batch):
        """Runs in self._exec (single worker thread). One padded batch generate."""
        import torch
        from transformers import GenerationConfig

        device = self.model.get_input_embeddings().weight.device  # device_map-aware input placement
        max_p = max(r.prompt_len for r in batch)
        sp = batch[
            0
        ].sp  # bucketed by full sampling-param signature -> representative of the bucket
        pad_id = sp["pad"] if sp["pad"] is not None else 0
        # LEFT-pad (real prompt right-aligned). HF warns that right-padding corrupts decoder
        # generation (it recommends padding_side='left'); for the conv arch the first generated
        # token's receptive field would otherwise land on pad tokens. generate appends at max_p
        # regardless of pad side, so the response slice row[max_p:] is unchanged.
        input_ids = torch.full((len(batch), max_p), pad_id, dtype=torch.long, device=device)
        attn = torch.zeros((len(batch), max_p), dtype=torch.long, device=device)
        for i, r in enumerate(batch):
            off = max_p - r.prompt_len
            input_ids[i, off:] = torch.tensor(r.prompt_ids, dtype=torch.long, device=device)
            attn[i, off:] = 1
        max_tokens = max(r.sp["max_tokens"] for r in batch)
        gen_cfg = GenerationConfig(
            do_sample=sp["do_sample"],
            num_beams=1,
            temperature=max(sp["temperature"], 1e-6) if sp["do_sample"] else 1.0,
            top_p=sp["top_p"],
            top_k=max(0, sp["top_k"]),
            max_new_tokens=int(max_tokens),
            eos_token_id=sp["eos"],
            pad_token_id=sp["pad"],
        )
        with (
            torch.no_grad(),
            torch.autocast(
                device_type=device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"
            ),
        ):
            out = self.model.generate(
                input_ids=input_ids,
                attention_mask=attn,
                generation_config=gen_cfg,
                return_dict_in_generate=True,
                use_cache=True,
            )
        seqs = out.sequences  # [B, max_p + gen]
        results = []
        for i, _r in enumerate(batch):
            row = seqs[i].tolist()
            # New tokens are appended at position max_p for EVERY row regardless of pad side, so the
            # response lives at row[max_p:]. The OLD slice
            # row[prompt_len:prompt_len+max_tokens] grabbed (max_p-prompt_len) pad tokens (== eos
            # by default) for any shorter prompt, making verl see the response as pre-terminated
            # (review issue #3). max_p+max_tokens never overruns: HF pads out.sequences to
            # max_p + max_new_tokens (= max_tokens here) with pad_token_id for early-stopped rows.
            resp = row[max_p : max_p + max_tokens]
            # Trim at the first EOS (incl.): HF pads early-stopped rows out to max_new_tokens, so a
            # fixed-width slice would return [tok, eos, pad, pad, ...]. verl's agent loop builds an
            # all-ones response_mask over the returned tokens (single_turn_agent_loop.py:71), so pad
            # tail tokens would contaminate log-probs/loss/reward/response_length. Trim so only the
            # real response remains; report eos vs length.
            eos_idx = _first_eos_index(resp, sp["eos"])
            if eos_idx is not None:
                resp = resp[: eos_idx + 1]
                stop_reason = "eos"
            else:
                stop_reason = "length"
            results.append(GenerationOutput(token_ids=resp, stop_reason=stop_reason))
        return results

    async def set_updating(self, flag: bool):
        """Bracket a multi-chunk weight update: pause the scheduler for the WHOLE push.

        Each chunk's load takes the gen lock individually, so without this bracket a batch
        scheduled between chunks samples half-old/half-new weights. A deadline bounds a lost
        resume (pusher died mid-update): the scheduler resumes and logs loudly rather than
        freezing rollout forever.
        """
        self._updating = flag
        self._updating_deadline = time.monotonic() + _UPDATE_PAUSE_TIMEOUT_S if flag else 0.0
        return True

    async def load_weights(self, state_dict, global_steps=None):
        async with self._gen_lock:
            _load_checked(self.model, state_dict)
        if global_steps is not None:
            self.global_steps = global_steps
        return True

    async def load_weights_from_ipc(self, handles, global_steps=None):
        """Receive CUDA-IPC handles and load_state_dict. Each handle is the ``(func, args)`` tuple
        from ``torch.multiprocessing.reductions.reduce_tensor``. Stage 3: remap ``args[6]`` to each
        param's ACTUAL device (device_map-aware) so the IPC tensor opens on the right GPU;
        falls back
        to the first param's device for buffers/unknown names (load_state_dict fixes placement)."""
        async with self._gen_lock:
            default_dev = next(self.model.parameters()).device.index
            state_dict = {}
            for name, handle in handles:
                func, args = handle
                a = list(args)
                a[6] = self._param_device.get(name, default_dev)
                state_dict[name] = func(*a)
            _load_checked(self.model, state_dict)
        if global_steps is not None:
            self.global_steps = global_steps
        return True

    # ---- control RPCs RolloutReplica fans out (replica.py:265-299) ----
    async def wake_up(self, *args, **kwargs):
        return {}

    async def sleep(self, *args, **kwargs):
        return {}

    async def clear_kv_cache(self, *args, **kwargs):
        return {}

    async def set_global_steps(self, global_steps):
        self.global_steps = global_steps
        return {}

    async def abort_all_requests(self, *args, **kwargs):
        # Drain queued requests as aborted; in-flight batches resolve aborted after they finish
        # (HF generate has no mid-step cancellation hook).
        while True:
            try:
                r = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            self._aborted.add(r.request_id)
            if not r.future.done():
                r.future.set_result(GenerationOutput(token_ids=[], stop_reason="aborted"))
        # Also mark the currently-running batch's requests aborted: they already left
        # the queue so the drain loop above can't reach them. Adding them to _aborted makes the
        # in-flight _run_batch return aborted results once its generate finishes (HF generate has no
        # mid-step cancellation hook).
        self._aborted |= self._in_flight
        return {}

    async def resume_generation(self, *args, **kwargs):
        # verl pairs abort_all_requests -> resume_generation each step (replica.py:277-279). Trim
        # _aborted to only the still-in-flight ids: a plain .clear() would UN-ABORT an
        # in-flight batch if its generate (running in the executor thread) hasn't finished by resume
        # time — the event loop processes resume before the executor completes, so _run_batch's
        # post-generate check would find _aborted empty and return a normal completion instead of
        # aborted. Intersection keeps the in-flight aborts, clears the stale ones (leak fix).
        self._aborted &= self._in_flight
        return {}

    def get_server_address(self):
        return "hf-server"

    def get_device_distribution(self):
        """Debug aid: {cuda_device_index: num_params} — verifies Stage 3 device_map spread."""
        from collections import Counter

        return dict(Counter(self._param_device.values()))

    def get_master_address(self):
        return "hf-server"
