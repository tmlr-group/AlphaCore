"""Core provides mechanisms; a caller must provide the selected policy data."""

import json

import pytest

from alphacore.execution.output import OutputAccumulator
from alphacore.execution.sandbox.base import SandboxLifecycleManager, SandboxProfileError
from alphacore.execution.tools.base import ToolRequest, ToolResponse, ToolSpec
from alphacore.execution.tools.registry import ToolCatalog


def test_catalog_has_no_implicit_application_tools():
    with pytest.raises(TypeError, match="specs"):
        ToolCatalog()
    assert ToolCatalog([]).list_specs(include_internal=True) == ()


def test_lifecycle_requires_an_explicit_profile():
    with pytest.raises(SandboxProfileError, match="explicit default_profile"):
        SandboxLifecycleManager(backend_factory=lambda _: object())


def test_tool_records_retain_copied_arguments_and_declared_json_contract():
    arguments = {"rows": [{"x": 1}]}
    request = ToolRequest("call", "custom", arguments)
    arguments["rows"][0]["x"] = 2
    assert request.arguments == {"rows": [{"x": 1}]}
    with pytest.raises(ValueError):
        ToolResponse("call", "custom", stdout="NaN", stdout_format="json")
    response = ToolResponse("call", "custom", stdout='{"ok":true}', stdout_format="json")
    assert json.loads(response.stdout) == {"ok": True}


def test_spec_is_immutable_and_exports_fresh_schema():
    spec = ToolSpec("custom", "An explicitly chosen tool", {"type": "object"})
    exported = spec.to_openai_tool()
    exported["function"]["parameters"]["type"] = "array"
    assert spec.to_openai_tool()["function"]["parameters"]["type"] == "object"


def test_stream_capture_preserves_full_bytes_with_bounded_utf8_tail():
    payload = b"prefix\n" + ("\N{GRINNING FACE}" * 10000).encode() + b"\nactual-tail\n"
    accumulator = OutputAccumulator(max_bytes=128, max_lines=2)
    try:
        for offset in range(0, len(payload), 127):
            accumulator.append(payload[offset : offset + 127])
        snapshot = accumulator.finish()
        assert snapshot.capture_path.read_bytes() == payload
        assert snapshot.truncation.total_bytes == len(payload)
        assert snapshot.truncation.truncated
        assert len(snapshot.content.encode()) <= 128
        assert snapshot.content.endswith("actual-tail\n")
    finally:
        accumulator.finish().capture_path.unlink(missing_ok=True)
