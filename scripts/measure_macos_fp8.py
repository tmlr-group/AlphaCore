"""Measure the local FP8 endpoint and check retrieval near its context limit."""

import argparse
import json
import random
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from tokenizers import Tokenizer

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
parser.add_argument("tokenizer", type=Path)
parser.add_argument(
    "--only",
    choices=("speed", "context-32k", "context-128k", "context-overflow", "context-262k"),
    help="Repeat one measurement without rerunning the full sequence.",
)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=False)
tokenizer = Tokenizer.from_file(str(args.tokenizer))
opener = build_opener(ProxyHandler({}))
base = "http://127.0.0.1:18952/v1"
model = "qwen3.8-27b-fp8"
capacity = 262144


def request(path, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    return opener.open(
        Request(base + path, data=body, headers={"Content-Type": "application/json"}), timeout=3600
    )


def record(name, data):
    (args.output / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps({"case": name, **data}), flush=True)


def payload(prompt, max_tokens):
    return {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "top_p": 1,
        "seed": 7,
        "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": False},
    }


def make_prompt(target, case, tail):
    rng = random.Random(case)
    head = f"Document {case}. Archive header reference code: NIMBUS-739214.\n"
    filler = "".join(
        f"Ledger entry {i}: ordinary warehouse stock count {rng.randrange(100000, 999999)}.\n"
        for i in range(target // 6 + 20)
    )
    lo, hi = 0, len(filler)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        count = len(tokenizer.encode(head + filler[:mid] + tail, add_special_tokens=False).ids)
        if count <= target:
            lo = mid
        else:
            hi = mid - 1
    text = head + filler[:lo] + tail
    return text, len(tokenizer.encode(text, add_special_tokens=False).ids)


def speed(case, serial):
    tail = (
        "\nWrite a numbered list of 200 original short English sentences about astronomy. "
        "Start at 1. Keep writing."
    )
    text, count = make_prompt(2048, 100 + serial, tail)
    body = payload(text, 128)
    body.update(stream=True, stream_options={"include_usage": True})
    began = time.monotonic()
    first = None
    usage = {}
    finish = None
    with request("/chat/completions", body) as response:
        for line in response:
            if not line.startswith(b"data:"):
                continue
            value = line[5:].strip()
            if value == b"[DONE]":
                break
            event = json.loads(value)
            usage = event.get("usage") or usage
            for choice in event.get("choices", []):
                if first is None and choice.get("delta", {}).get("content"):
                    first = time.monotonic()
                finish = choice.get("finish_reason") or finish
    assert first is not None and usage.get("completion_tokens", 0) > 0
    record(
        case,
        {
            "client_ttft_seconds": round(first - began, 3),
            "wall_seconds": round(time.monotonic() - began, 3),
            "raw_prompt_tokens": count,
            "usage": usage,
            "finish_reason": finish,
        },
    )


def context(case, target, serial, overflow=False):
    tail = (
        "\nQuestion: What is the exact archive header reference code at the beginning? "
        "Reply with the code only."
    )
    text, count = make_prompt(target, serial, tail)
    began = time.monotonic()
    print(f"{case}: sending {count} raw tokens", flush=True)
    try:
        with request("/chat/completions", payload(text, 24)) as response:
            result = json.load(response)
    except HTTPError as err:
        error = err.read().decode(errors="replace")
        record(
            case,
            {
                "status": err.code,
                "raw_prompt_tokens": count,
                "error": error,
                "wall_seconds": round(time.monotonic() - began, 3),
            },
        )
        if (
            overflow
            and err.code in (400, 413, 422)
            and any(s in error.lower() for s in ("context", "token", "length"))
        ):
            return
        raise
    choice = result["choices"][0]
    answer = choice["message"]["content"].strip()
    usage = result["usage"]
    passed = (
        not overflow
        and answer == "NIMBUS-739214"
        and usage["prompt_tokens"] >= count
        and choice["finish_reason"] == "stop"
        and usage["prompt_tokens"] + 24 <= capacity
    )
    record(
        case,
        {
            "status": 200,
            "answer": answer,
            "passed": passed,
            "usage": usage,
            "raw_prompt_tokens": count,
            "wall_seconds": round(time.monotonic() - began, 3),
            "finish_reason": choice["finish_reason"],
        },
    )
    if not passed:
        raise RuntimeError(f"{case} did not satisfy the retrieval or boundary check")


with request("/models") as response:
    listing = json.load(response)
assert any(row["id"] == model and row["max_model_len"] == capacity for row in listing["data"]), (
    listing
)
record("models", listing)
if args.only in (None, "speed"):
    speed("speed-warmup", 0)
    for run in range(1, 4):
        speed(f"speed-{run}", run)
for case, target, serial in (
    ("context-32k", 32700, 321),
    ("context-128k", 131000, 1281),
    ("context-overflow", 262200, 2621),
    ("context-262k", 262075, 2622),
):
    if args.only in (None, case):
        context(case, target, serial, overflow=case == "context-overflow")
