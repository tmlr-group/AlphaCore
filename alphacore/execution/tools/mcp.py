"""Explicit MCP catalog registration and bounded dispatch transport."""

from __future__ import annotations

import concurrent.futures
import json
import uuid
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Protocol

import anyio
from mcp import types
from mcp.server.lowlevel import Server

from alphacore.execution.tools.base import ExecutionContext, ToolSpec
from alphacore.execution.tools.mcp_content import mcp_content_blocks


class DispatchBridge(Protocol):
    def dispatch(self, action: dict[str, Any], context: ExecutionContext) -> Any: ...


@dataclass(frozen=True, slots=True, init=False)
class ResolvedMCPTools:
    """One validated, ordered tool selection ready for MCP registration.

    Entry points supply their authoritative catalog explicitly. An empty catalog
    never falls back to another provider or application default.
    """

    specs: tuple[ToolSpec, ...]

    def __init__(
        self,
        tool_ids: Sequence[str],
        *,
        specs: Sequence[ToolSpec],
    ) -> None:
        if isinstance(tool_ids, (str, bytes)) or not tool_ids:
            raise ValueError("tool_ids must be a non-empty sequence of tool ids")
        requested_ids = tuple(str(tool_id) for tool_id in tool_ids)
        if isinstance(specs, (str, bytes)) or not isinstance(specs, Sequence):
            raise TypeError("specs must be a sequence of ToolSpec records")
        supplied = tuple(specs)
        if any(not isinstance(spec, ToolSpec) for spec in supplied):
            raise TypeError("specs must contain ToolSpec records")
        by_id = {spec.tool_id: spec for spec in supplied}
        if len(by_id) != len(supplied):
            raise ValueError("specs must have unique tool ids")
        try:
            selected_specs = tuple(by_id[tool_id] for tool_id in requested_ids)
        except KeyError as exc:
            raise KeyError(f"unknown injected tool id: {exc.args[0]}") from exc
        for spec in selected_specs:
            if not spec.model_visible:
                raise ValueError(f"tool {spec.tool_id!r} is internal and must not be bridged")

        object.__setattr__(self, "specs", selected_specs)


def build_resolved_mcp_server(
    bridge: DispatchBridge,
    context: ExecutionContext,
    *,
    tools: ResolvedMCPTools,
    result_projector: Callable[[Any, str], dict[str, Any]],
    instructions: str,
    name: str,
) -> Server:
    """Register an explicit catalog; the caller owns observation and feedback policy."""
    if not isinstance(tools, ResolvedMCPTools):
        raise TypeError("tools must be a ResolvedMCPTools selection")
    if not callable(result_projector):
        raise TypeError("result_projector must be callable")
    if not isinstance(instructions, str) or not isinstance(name, str) or not name:
        raise ValueError("instructions and a non-empty server name must be explicit strings")

    @asynccontextmanager
    async def bridge_lifespan(
        _: Server,
    ) -> AsyncIterator[concurrent.futures.ThreadPoolExecutor]:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"{name}-mcp"
        ) as executor:
            yield executor

    server: Server = Server(name, instructions=instructions, lifespan=bridge_lifespan)

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(
                name=spec.tool_id,
                description=spec.description,
                inputSchema=_thaw(spec.parameters),
            )
            for spec in tools.specs
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(tool_id: str, arguments: dict[str, Any]) -> types.CallToolResult:
        action = {
            "id": f"mcp-{uuid.uuid4().hex[:12]}",
            "function": {"name": tool_id, "arguments": dict(arguments or {})},
        }
        result = await _dispatch_in_worker(
            server.request_context.lifespan_context, bridge, action, context
        )
        payload = result_projector(result, tool_id)
        return types.CallToolResult(
            content=_result_content(result, payload),
            structuredContent=payload,
            isError=not payload["ok"],
        )

    return server


async def _dispatch_in_worker(
    executor: concurrent.futures.ThreadPoolExecutor,
    bridge: DispatchBridge,
    action: dict[str, Any],
    context: ExecutionContext,
) -> Any:
    await anyio.lowlevel.checkpoint()
    future = executor.submit(bridge.dispatch, action, context)
    try:
        while not future.done():
            await anyio.sleep(0.01)
        return future.result()
    finally:
        # Discard cancelled requests still queued; an in-flight dispatch must finish.
        future.cancel()


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_thaw(item) for item in value]
    return value


def _result_content(
    result: Any, payload: Mapping[str, Any]
) -> list[types.TextContent | types.ImageContent]:
    content_blocks = getattr(result, "content_blocks", None)
    payload_block = {"type": "text", "text": json.dumps(dict(payload), sort_keys=True)}
    if not callable(content_blocks):
        # Canonical text already follows the caller's max_stream_bytes policy.
        return [types.TextContent(**payload_block)]

    # Remote results lead with the canonical payload, followed by optional
    # model-visible media. Rebuild that payload after adding MCP guidance.
    blocks = [payload_block]
    blocks.extend(content_blocks()[1:])
    return [
        types.TextContent(**block) if block["type"] == "text" else types.ImageContent(**block)
        for block in mcp_content_blocks(blocks)
    ]
