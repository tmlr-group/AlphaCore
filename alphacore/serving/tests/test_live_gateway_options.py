"""Provider controls must not obscure which part of a stream is missing."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "live_witness", Path(__file__).parents[1] / "scripts/check_live_gateway.py"
)
witness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(witness)


def test_provider_profiles_preserve_original_and_allow_explicit_controls():
    original = witness.request_fields("llama-cpp", "{}")
    assert original["chat_template_kwargs"] == {"enable_thinking": False}
    ollama = witness.request_fields("ollama", '{"max_tokens":16}')
    assert ollama["reasoning_effort"] == "none"
    assert "chat_template_kwargs" not in ollama
    assert ollama["max_tokens"] == 16


@pytest.mark.parametrize("value", ["[]", '{"stream":false}', '{"max_tokens":0}'])
def test_unsafe_or_unbounded_witness_fields_are_rejected(value):
    with pytest.raises(ValueError):
        witness.request_fields("ollama", value)


@pytest.mark.parametrize(
    "done,text,usage,expected",
    [
        (True, "", {"completion_tokens": 8}, (True, False, True)),
        (False, "ready", {"completion_tokens": 1}, (False, True, True)),
        (True, "ready", None, (True, True, False)),
        (True, "ready", {"completion_tokens": 1}, (True, True, True)),
    ],
)
def test_stream_diagnostics_are_independent(done, text, usage, expected):
    checks = witness.stream_checks(done, text, usage, 8)
    assert tuple(checks.values()) == expected
