"""Present server-described workspace operations as MCP tools."""

from __future__ import annotations

import asyncio
import json

from alphacore.workspace_client.http_client import WorkspaceClient, WorkspaceError


def create_server(client: WorkspaceClient, *, operations=None, server_name="workspace-tools"):
    from mcp.server import Server
    from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations

    server = Server(server_name)
    selected = None if operations is None else frozenset(operations)

    async def admitted():
        capability = await asyncio.to_thread(client.capabilities)
        available = {}
        for operation in capability["operations"]:
            if not operation["permitted"]:
                continue
            hints = operation.get("annotations")
            fields = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
            if not isinstance(hints, dict) or any(
                type(hints.get(key)) is not bool for key in fields
            ):
                raise ValueError("Workspace service must supply explicit MCP operation annotations")
            available[operation["name"]] = (operation, ToolAnnotations(**hints))
        if selected is not None and not selected <= available.keys():
            raise ValueError(
                "Requested MCP operations exceed the current credential's capabilities"
            )
        return {
            name: value
            for name, value in available.items()
            if (value[1].readOnlyHint if selected is None else name in selected)
        }

    @server.list_tools()
    async def list_tools():
        return [
            Tool(
                name=name,
                description=op.get("description", f"Workspace operation {name}"),
                inputSchema=op["input_schema"],
                annotations=annotations,
            )
            for name, (op, annotations) in (await admitted()).items()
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


async def serve(client, *, operations=None, server_name="workspace-tools"):
    from mcp.server.stdio import stdio_server

    server = create_server(client, operations=operations, server_name=server_name)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())
