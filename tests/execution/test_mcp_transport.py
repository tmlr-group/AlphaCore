"""MCP transports require explicit catalogs and application projection callbacks."""

import concurrent.futures
import json
import threading

import anyio
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from alphacore.execution.tools.base import ExecutionContext, ToolSpec
from alphacore.execution.tools.mcp import (
    ResolvedMCPTools,
    _dispatch_in_worker,
    build_resolved_mcp_server,
)

CONTEXT = ExecutionContext(session_id="core-mcp-transport")
SPEC = ToolSpec(tool_id="explicit", description="Caller selected", parameters={"type": "object"})


def test_transport_has_no_implicit_catalog_or_result_policy():
    with pytest.raises(TypeError, match="specs"):
        ResolvedMCPTools(("explicit",))
    with pytest.raises(KeyError, match="unknown injected"):
        ResolvedMCPTools(("explicit",), specs=())
    with pytest.raises(TypeError, match="result_projector"):
        build_resolved_mcp_server(
            object(),
            CONTEXT,
            tools=ResolvedMCPTools(("explicit",), specs=(SPEC,)),
            name="provider",
            instructions="Caller instructions",
        )


def test_actual_mcp_transport_keeps_order_media_and_explicit_projection():
    calls = []

    class Result:
        def content_blocks(self):
            return [
                {"type": "text", "text": "old payload"},
                {"type": "image", "data": "cGl4ZWxz", "mimeType": "image/png"},
            ]

    class Bridge:
        def dispatch(self, action, context):
            calls.append((action, context, threading.current_thread().name))
            return Result()

    def project(result, tool_id):
        assert isinstance(result, Result)
        return {"ok": False, "tool": tool_id, "guidance": "Caller feedback", "text": "bounded"}

    server = build_resolved_mcp_server(
        Bridge(),
        CONTEXT,
        tools=ResolvedMCPTools(("explicit",), specs=(SPEC,)),
        result_projector=project,
        name="provider",
        instructions="Caller instructions",
    )

    async def run():
        async with create_connected_server_and_client_session(
            server, raise_exceptions=True
        ) as client:
            assert [
                (tool.name, tool.description) for tool in (await client.list_tools()).tools
            ] == [("explicit", "Caller selected")]
            result = await client.call_tool("explicit", {"value": 7})
            assert result.isError
            assert result.structuredContent["guidance"] == "Caller feedback"
            assert json.loads(result.content[0].text) == result.structuredContent
            assert result.content[1].type == "image"
            assert result.content[1].data == "cGl4ZWxz"

    anyio.run(run)
    assert len(calls) == 1
    action, context, worker = calls[0]
    assert action["function"] == {"name": "explicit", "arguments": {"value": 7}}
    assert context is CONTEXT
    assert worker.startswith("provider-mcp")


def test_cancelled_queued_dispatch_never_executes():
    occupied = threading.Event()
    release = threading.Event()
    dispatched = []

    def hold():
        occupied.set()
        assert release.wait(3)

    class Bridge:
        def dispatch(self, action, context):
            dispatched.append(action)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        running = executor.submit(hold)
        assert occupied.wait(1)

        async def run():
            with anyio.move_on_after(0.04) as scope:
                await _dispatch_in_worker(executor, Bridge(), {"id": "queued"}, CONTEXT)
            assert scope.cancel_called

        try:
            anyio.run(run)
        finally:
            release.set()
        running.result(timeout=1)
    assert dispatched == []
