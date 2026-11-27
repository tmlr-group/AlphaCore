"""Official MCP stdio adapter over the same scoped native workspace HTTP API."""

from __future__ import annotations

import asyncio
import json

from alphacore.workspace_client.http_client import WorkspaceClient, WorkspaceError


def create_server(client: WorkspaceClient, *, operations=None):
    from mcp.server import Server
    from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations

    server = Server("diana-native-workspace")
    selected = None if operations is None else frozenset(operations)

    async def admitted():
        capability = await asyncio.to_thread(client.capabilities)
        available = {op["name"]: op for op in capability["operations"] if op["permitted"]}
        if selected is not None and not selected <= available.keys():
            raise ValueError(
                "Requested MCP operations exceed the current credential's capabilities"
            )
        read_mutations = {"export.prepare", "export.start", "export.cancel", "export.recover"}
        return {
            name: op
            for name, op in available.items()
            if (
                op["scope"] == "read" and name not in read_mutations
                if selected is None
                else name in selected
            )
        }

    @server.list_tools()
    async def list_tools():
        return [
            Tool(
                name=name,
                description=(
                    f"Native Diana operation {name}; "
                    "workspace-scoped canonical receipt and permissions."
                ),
                inputSchema=op["input_schema"],
                annotations=ToolAnnotations(
                    readOnlyHint=op["scope"] == "read"
                    and name
                    not in {"export.prepare", "export.start", "export.cancel", "export.recover"},
                    destructiveHint=op["scope"] == "retain",
                    idempotentHint=True,
                    openWorldHint=op["scope"] in {"notify", "trial", "experiment"}
                    or name in {"export.publish_step", "export.schedule_tick"},
                ),
            )
            for name, op in (await admitted()).items()
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        try:
            if name not in await admitted():
                raise ValueError("MCP operation is not admitted")
            result = await asyncio.to_thread(client.execute, name, arguments or {})
            return CallToolResult(
                content=[
                    TextContent(
                        type="text", text=json.dumps(result, ensure_ascii=False, allow_nan=False)
                    )
                ],
                isError=False,
            )
        except (ValueError, WorkspaceError) as error:
            return CallToolResult(content=[TextContent(type="text", text=str(error))], isError=True)

    return server


async def serve(client, *, operations=None):
    from mcp.server.stdio import stdio_server

    server = create_server(client, operations=operations)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())
