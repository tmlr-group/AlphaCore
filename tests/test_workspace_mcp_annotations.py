"""The operation owner supplies MCP presentation and side-effect facts."""

import asyncio
import json

import pytest
from mcp import types

from alphacore.workspace_client.mcp_server import create_server


class Client:
    def __init__(self):
        self.operations = [
            self.operation("export.start", "write", read_only=True),
            self.operation("new.read_scope_mutation", "read", read_only=False),
        ]
        self.executed = []

    @staticmethod
    def operation(name, scope, *, read_only):
        return {
            "name": name,
            "scope": scope,
            "permitted": True,
            "description": "Description supplied by the operation owner",
            "input_schema": {"type": "object"},
            "annotations": {
                "readOnlyHint": read_only,
                "destructiveHint": not read_only,
                "idempotentHint": False,
                "openWorldHint": False,
            },
        }

    def capabilities(self):
        return {"operations": self.operations}

    def execute(self, operation, arguments):
        self.executed.append((operation, arguments))
        return {"ok": True}


def list_tools(server):
    return asyncio.run(
        server.request_handlers[types.ListToolsRequest](types.ListToolsRequest(method="tools/list"))
    ).root.tools


def call_tool(server, name):
    return asyncio.run(
        server.request_handlers[types.CallToolRequest](
            types.CallToolRequest(
                method="tools/call", params=types.CallToolRequestParams(name=name, arguments={})
            )
        )
    ).root


def test_server_metadata_overrides_names_and_permission_scope_labels():
    client = Client()
    tools = list_tools(create_server(client))
    assert [tool.name for tool in tools] == ["export.start"]
    assert tools[0].description == client.operations[0]["description"]
    assert tools[0].annotations.idempotentHint is False
    assert tools[0].annotations.openWorldHint is False


def test_explicit_mutation_and_live_revocation_use_the_same_authority():
    client = Client()
    name = "new.read_scope_mutation"
    server = create_server(client, operations=[name])
    assert [tool.name for tool in list_tools(server)] == [name]
    assert json.loads(call_tool(server, name).content[0].text) == {"ok": True}
    client.operations[1]["permitted"] = False
    response = call_tool(server, name)
    assert response.isError
    assert len(client.executed) == 1


@pytest.mark.parametrize("invalid", [None, {}, {"readOnlyHint": "true"}])
def test_missing_or_ambiguous_annotations_fail_closed(invalid):
    client = Client()
    client.operations[0]["annotations"] = invalid
    with pytest.raises(ValueError, match="explicit MCP operation annotations"):
        list_tools(create_server(client))
