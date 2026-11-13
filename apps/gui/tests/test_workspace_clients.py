"""Python, CLI and official MCP use one real scoped native HTTP authority."""

import asyncio
import json
import os
import socket
import sys
import threading
import time

import pytest
import uvicorn
from alphacore_gui.evaluation.app import create_app

from alphacore.access import AccessStore
from alphacore.workspace import WorkspaceClient, WorkspaceError


@pytest.fixture
def workspace_server(tmp_path):
    identity = AccessStore(tmp_path / "identity")
    identity.register_workspace("one", "One", tmp_path / "one")
    identity.register_workspace("two", "Two", tmp_path / "two")
    identity.bootstrap("admin", "admin-fixture-password", ["one", "two"])
    session = identity.login("admin", "admin-fixture-password")
    admin = identity.authenticate(session["token"], "one")
    invite = identity.invite(admin, username="viewer", role="viewer")
    identity.accept_invitation(invite["token"], "viewer-fixture-password")
    viewer = identity.login("viewer", "viewer-fixture-password")
    app = create_app(
        results_dir=tmp_path / "one",
        configs_dir=tmp_path / "configs",
        identity_dir=tmp_path / "identity",
        workspace_id="one",
    )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(32)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    until = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < until:
        time.sleep(0.02)
    assert server.started
    yield f"http://127.0.0.1:{sock.getsockname()[1]}", identity, admin, viewer
    server.should_exit = True
    thread.join(15)
    sock.close()
    assert not thread.is_alive()


def test_python_and_cli_share_scopes_and_revocation(
    workspace_server, tmp_path, monkeypatch, capsys
):
    from alphacore_cli.workspace import main

    url, identity, admin, viewer = workspace_server
    client = WorkspaceClient(url, workspace_id="one", token=viewer["token"])
    assert client.execute("governance.doctor")["identity"] == "multi_user"
    with pytest.raises(WorkspaceError) as failure:
        client.execute("assets.save", {})
    assert failure.value.status == 403
    monkeypatch.setenv("DIANA_CLIENT_TEST_TOKEN", viewer["token"])
    assert (
        main(
            [
                "--url",
                url,
                "--workspace",
                "one",
                "--credential-env",
                "DIANA_CLIENT_TEST_TOKEN",
                "capabilities",
            ]
        )
        == 0
    )
    capability = json.loads(capsys.readouterr().out)
    assert capability["workspace"]["role"] == "viewer"
    payload = tmp_path / "input.json"
    payload.write_text("{}")
    assert (
        main(
            [
                "--url",
                url,
                "--workspace",
                "one",
                "--credential-env",
                "DIANA_CLIENT_TEST_TOKEN",
                "call",
                "assets.save",
                "--input",
                str(payload),
            ]
        )
        == 2
    )
    identity.revoke(
        identity.authenticate(viewer["token"], "one"), credential_id=viewer["credential_id"]
    )
    with pytest.raises(WorkspaceError) as failure:
        client.execute("governance.doctor")
    assert failure.value.status == 403
    with pytest.raises(WorkspaceError):
        WorkspaceClient(url, workspace_id="two", token=viewer["token"]).capabilities()


def test_official_mcp_stdio_conformance_and_live_revocation(workspace_server, tmp_path):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    url, identity, admin, viewer = workspace_server

    async def exercise():
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "alphacore_cli.workspace",
                "--url",
                url,
                "--workspace",
                "one",
                "--credential-env",
                "MCP_FIXTURE_TOKEN",
                "mcp",
            ],
            env={
                "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
                "MCP_FIXTURE_TOKEN": viewer["token"],
                "TMPDIR": str(tmp_path),
            },
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert "governance.doctor" in names
            assert not {"assets.save", "backup.create", "export.start"} & names
            response = await session.call_tool("governance.doctor", {})
            assert not response.isError
            assert json.loads(response.content[0].text)["profile"] == "native"
            denied = await session.call_tool("assets.save", {})
            assert denied.isError
            identity.revoke(
                identity.authenticate(viewer["token"], "one"), credential_id=viewer["credential_id"]
            )
            revoked = await session.call_tool("governance.doctor", {})
            assert revoked.isError

    asyncio.run(exercise())
