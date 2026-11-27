"""Regression tests for the Qwen3.8 FP8 endpoint probe's HTTP error handling."""

import importlib.util
import io
import json
from contextlib import nullcontext
from pathlib import Path
from urllib.error import HTTPError

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[3]
    / "alphacore/serving/benchmarks/measure_qwen38_fp8_endpoint.py"
)
spec = importlib.util.spec_from_file_location("measure_macos_fp8", SCRIPT)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

OVERFLOW_BODY = json.dumps(
    {
        "error": {
            "message": "Prompt is too long: 262212 tokens > 262144 maximum context length",
            "type": "invalid_request_error",
            "param": None,
            "code": "context_length_exceeded",
        }
    }
)


@pytest.mark.parametrize(
    ("status", "body", "overflow", "accepted"),
    [
        pytest.param(400, OVERFLOW_BODY, True, True, id="expected-oMLX-error"),
        pytest.param(
            400,
            '{"error":{"message":"Invalid max_tokens parameter","code":"invalid_request_error"}}',
            True,
            False,
            id="unrelated-token-error",
        ),
        pytest.param(413, OVERFLOW_BODY, True, False, id="wrong-http-status"),
        pytest.param(400, "context length exceeded", True, False, id="plain-text"),
        pytest.param(400, '{"error":"context_length_exceeded"}', True, False, id="wrong-shape"),
        pytest.param(400, OVERFLOW_BODY, False, False, id="ordinary-retrieval"),
    ],
)
def test_context_probe_requires_structured_overflow_error(
    tmp_path, monkeypatch, status, body, overflow, accepted
):
    def reject(path, payload):
        raise HTTPError(
            probe.base + path, status, "request rejected", {}, io.BytesIO(body.encode())
        )

    monkeypatch.setattr(probe, "request", reject)
    monkeypatch.setattr(probe, "make_prompt", lambda *args: ("test prompt", 262200))

    with nullcontext() if accepted else pytest.raises(HTTPError):
        probe.context(tmp_path, None, "context-test", 262200, 2621, overflow=overflow)

    record = json.loads((tmp_path / "context-test.json").read_text())
    assert record["status"] == status
    assert record["raw_prompt_tokens"] == 262200
    assert record["error"] == body
