"""Python, CLI and official MCP use one real scoped native HTTP authority."""

import asyncio
import json
import os
import socket
import sys
import threading
import time

import pytest

pytest.importorskip("alphadiana.evaluation_service.api")

import uvicorn
from alphacore_gui.evaluation.app import create_app

from alphacore.security.accounts_and_permissions import AccessStore
from alphacore.workspace_client.http_client import WorkspaceClient, WorkspaceError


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


@pytest.mark.parametrize(
    "scenario,state,expected_code",
    [
        ("pass", "pass", 0),
        ("regression", "quality_regression", 1),
        ("missing", "no_data", 2),
        ("provider", "execution_failure", 3),
        ("verifier", "evaluation_failure", 3),
    ],
)
def test_cli_machine_gate_uses_canonical_http_outcome(
    workspace_server, tmp_path, monkeypatch, capsys, scenario, state, expected_code
):
    from alphacore_cli.workspace import main
    from alphadiana.benchmarks.base import BenchmarkTask
    from alphadiana.harness.base import AgentResponse
    from alphadiana.results.store import ResultStore
    from alphadiana.scorer.base import ScoreResult
    from alphadiana.services.research.gates import GateWorkspace

    url, authority, admin, viewer = workspace_server
    root = authority.root_for("one")
    task = BenchmarkTask("task", "Public task", "PRIVATE-REFERENCE")
    for identity in ("baseline", "candidate"):
        store = ResultStore(
            str(root), identity, run_metadata={"scorer_name": "exact_match", "scorer_config": {}}
        )
        if identity == "candidate" and scenario in {"provider", "verifier"}:
            store.append_error(
                task,
                error={
                    "error": "fixture failure",
                    "error_type": "ProviderError" if scenario == "provider" else "VerifierError",
                },
            )
        elif identity == "candidate" and scenario == "missing":
            (root / "candidate.jsonl").write_text("")
        else:
            value = 0 if identity == "candidate" and scenario == "regression" else 1
            store.append(
                task,
                AgentResponse(answer="Output"),
                ScoreResult(bool(value), value, "PRIVATE-REFERENCE", "Output"),
            )
        store.save_manifest(
            {
                "run_id": identity,
                "benchmark_name": "fixture",
                "scorer_name": "exact_match",
                "num_samples": 1,
                "expected_task_ids": ["task"],
                "expected_task_count": 1,
                "expected_sample_count": 1,
            }
        )
    GateWorkspace(root, actor=admin).save_policy(
        policy_id="ci",
        expected_version=0,
        content={
            "schema": "diana.gate-policy.v1",
            "name": "CI",
            "minimum_coverage": 1,
            "maximum_regression": 0,
            "critical_cases": [],
            "require_approved_baseline": False,
        },
        request_id="ci-policy",
    )
    payload = tmp_path / "gate.json"
    payload.write_text(
        json.dumps(
            {"policy": {"id": "ci", "version": 1}, "baseline": "baseline", "candidate": "candidate"}
        )
    )
    monkeypatch.setenv("DIANA_CLIENT_TEST_TOKEN", viewer["token"])
    result = main(
        [
            "--url",
            url,
            "--workspace",
            "one",
            "--credential-env",
            "DIANA_CLIENT_TEST_TOKEN",
            "gate",
            "--input",
            str(payload),
        ]
    )
    emitted = json.loads(capsys.readouterr().out)
    assert result == emitted["exit_code"] == expected_code
    assert emitted["state"] == state
    assert "PRIVATE-REFERENCE" not in json.dumps(emitted)
    with pytest.raises(WorkspaceError):
        WorkspaceClient(url, workspace_id="two", token=viewer["token"]).capabilities()


def test_official_mcp_stdio_conformance_and_live_revocation(workspace_server, tmp_path):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    url, identity, _, viewer = workspace_server

    root = identity.root_for("one")
    (root / "indexed.jsonl").write_text(
        json.dumps(
            {
                "task_id": "recorded",
                "sample_index": 0,
                "score": 0,
                "score_status": "scored",
                "ground_truth": "PRIVATE-INDEX-REFERENCE",
            }
        )
        + "\n"
    )
    credentials = identity.login("admin", "admin-fixture-password")
    WorkspaceClient(url, workspace_id="one", token=credentials["token"]).execute(
        "index.step",
        {"run_id": "indexed", "expected_version": 0, "request_id": "prepare-index"},
    )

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
            population = await session.call_tool(
                "experiment.population", {"run_ids": ["not-admitted"]}
            )
            assert not population.isError
            expected = WorkspaceClient(url, workspace_id="one", token=viewer["token"]).execute(
                "experiment.population", {"run_ids": ["not-admitted"]}
            )
            assert json.loads(population.content[0].text) == expected
            indexed = await session.call_tool("index.query", {"run_id": "indexed"})
            expected_index = WorkspaceClient(
                url, workspace_id="one", token=viewer["token"]
            ).execute("index.query", {"run_id": "indexed"})
            assert not indexed.isError
            assert json.loads(indexed.content[0].text) == expected_index
            assert expected_index["items"][0]["source"]["workspace_id"] == "one"
            assert "PRIVATE-INDEX-REFERENCE" not in indexed.content[0].text
            assert "index.step" not in names
            denied = await session.call_tool("assets.save", {})
            assert denied.isError
            identity.revoke(
                identity.authenticate(viewer["token"], "one"), credential_id=viewer["credential_id"]
            )
            revoked = await session.call_tool("governance.doctor", {})
            assert revoked.isError

    asyncio.run(exercise())
