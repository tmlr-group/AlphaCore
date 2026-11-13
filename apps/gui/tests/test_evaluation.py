"""Core HTTP over real Diana state; constructed records require no model calls."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("alphadiana.evaluation_service.api")
from alphacore_gui.evaluation.app import create_app
from fastapi.testclient import TestClient


def dashboard_client(app):
    return TestClient(app, base_url="http://127.0.0.1:8000")


def saved_run(root, name="run"):
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{name}.jsonl"
    path.write_text(
        json.dumps({"task_id": "t", "sample_index": 0, "correct": True, "score": 1}) + "\n"
    )
    return path


def test_public_provider_import_has_no_transport_or_startup_effects(tmp_path):
    code = """
import os, pathlib, sys
before = dict(os.environ)
import alphadiana.evaluation_service.api as api
assert api.DASHBOARD_API_VERSION == 1
assert dict(os.environ) == before
for name in ('fastapi', 'uvicorn', 'alphacore_gui', 'alphaapollo', 'alphahebe'):
    assert name not in sys.modules
assert not list(pathlib.Path('.').iterdir())
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],
        cwd=tmp_path,
        env=dict(os.environ, ALPHADIANA_USE_HF_MIRROR="1"),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_instances_keep_results_and_domain_errors_separate(tmp_path):
    first = tmp_path / "first"
    source = saved_run(first)
    second = tmp_path / "second"
    saved_run(second, "other")
    app = create_app(results_dir=first, configs_dir=tmp_path / "configs")
    other = create_app(results_dir=second, configs_dir=tmp_path / "configs")
    with dashboard_client(app) as client, dashboard_client(other) as second_client:
        assert [row["run_id"] for row in client.get("/api/runs").json()] == ["run"]
        assert [row["run_id"] for row in second_client.get("/api/runs").json()] == ["other"]
        detail = client.get("/api/runs/run")
        assert detail.status_code == 200
        assert detail.json()["summary"]["accuracy"] == 1
        assert client.get("/api/runs/missing").status_code == 404
        assert client.get("/api/compare?runs=run").status_code == 400
        assert client.get("/api/compare").status_code == 422
        assert client.delete("/api/runs/run").status_code == 400
        assert source.exists()
        assert client.get("/api/jobs/missing").status_code == 404
        assert client.post("/api/jobs/missing/cancel").status_code == 400
        assert client.get("/api/analyses/missing/outputs").status_code == 404


def test_environment_names_and_config_remain_diana_operations(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text('TEST_API_KEY="private-fixture-value"\nORDINARY=value\n')
    app = create_app(
        results_dir=tmp_path / "results", configs_dir=tmp_path / "configs", dotenv_path=dotenv
    )
    with dashboard_client(app) as client:
        response = client.get("/api/env-keys")
        assert response.json() == {"keys": ["TEST_API_KEY"]}
        assert "private-fixture-value" not in response.text
        assert client.get("/api/runs/missing/config").status_code == 404
    service = app.state.service
    assert service.resolve_env_ref("$TEST_API_KEY") == "private-fixture-value"


def test_packaged_frontend_and_unknown_api(tmp_path):
    frontend = Path(__file__).parents[1] / "src/alphacore_gui/evaluation/web"
    assert (frontend / "index.html").is_file(), "Build the evaluation frontend before packaging"
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path)
    with dashboard_client(app) as client:
        for path in ("/", "/runs/run"):
            assert client.get(path).text == (frontend / "index.html").read_text()
        assert client.get("/api/no-such-route").status_code == 404
        for asset in (frontend / "assets").iterdir():
            assert client.get(f"/assets/{asset.name}").content == asset.read_bytes()


def test_routes_preserve_recorded_openapi_v1_contract(tmp_path):
    import json
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures" / "evaluation-openapi-v1.json"
    old = json.loads(fixture.read_text())
    new = create_app(results_dir=tmp_path, configs_dir=tmp_path).openapi()
    for path, contract in old["paths"].items():
        assert new["paths"][path] == contract
    # Binary responses retain their values. Continuous outcomes require nullable
    # binary rates and their canonical metric metadata; all other schemas stay frozen.
    summary_fixture = fixture.with_name("evaluation-summary-v1-continuous.json")
    old["components"]["schemas"]["RunSummaryResponse"] = json.loads(summary_fixture.read_text())
    assert new["components"] == old["components"]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://foreign.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_foreign_browser_post_cannot_cancel_a_job(tmp_path, headers):
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path)
    app.state.service.cancel_job = Mock(return_value={"status": "canceled"})
    with dashboard_client(app) as client:
        response = client.post("/api/jobs/known/cancel", data={"example": "value"}, headers=headers)
        assert response.status_code == 403
    app.state.service.cancel_job.assert_not_called()


@pytest.mark.parametrize("origin", [None, "http://127.0.0.1:8000", "http://localhost:5811"])
def test_local_dashboard_and_native_client_can_cancel_a_job(tmp_path, monkeypatch, origin):
    monkeypatch.setenv("ALPHADIANA_FRONTEND_PORT", "5811")
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path)
    app.state.service.cancel_job = Mock(return_value={"status": "canceled"})
    with dashboard_client(app) as client:
        headers = {} if origin is None else {"Origin": origin}
        assert client.post("/api/jobs/known/cancel", headers=headers).status_code == 200
    app.state.service.cancel_job.assert_called_once_with(job_id="known")


def test_foreign_host_cannot_read_local_dashboard(tmp_path):
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path)
    app.state.service.list_runs = Mock(return_value=[])
    with dashboard_client(app) as client:
        response = client.get("/api/runs", headers={"Host": "foreign.example:8000"})
        assert response.status_code == 400
    app.state.service.list_runs.assert_not_called()


@pytest.mark.parametrize("fetch_site", ["cross-site", "same-site"])
def test_cross_origin_get_cannot_probe_sandbox(tmp_path, fetch_site):
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path)
    app.state.service.probe_sandbox = AsyncMock(return_value={"ok": True})
    with dashboard_client(app) as client:
        path = "/api/sandboxes/example/probe"
        response = client.get(path, headers={"Sec-Fetch-Site": fetch_site})
        assert response.status_code == 403
        app.state.service.probe_sandbox.assert_not_called()
        assert client.get(path, headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    app.state.service.probe_sandbox.assert_awaited_once_with(sandbox_id="example")


def test_launcher_propagates_selected_frontend_port(tmp_path, monkeypatch):
    launcher = Path(__file__).parents[1] / "src/alphacore_gui/evaluation/run.sh"
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text("{}")
    programs = tmp_path / "bin"
    programs.mkdir()
    python = programs / "python"
    python.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-" ] && [ "$2" = "5173" ]; then exit 1; fi\n'
        'if [ "$1" = "-m" ]; then printf "%s" "$ALPHADIANA_FRONTEND_PORT" '
        '> "$DASHBOARD_PORT_RECEIPT"; fi\n'
    )
    npm = programs / "npm"
    npm.write_text("#!/bin/sh\nexit 0\n")
    for program in (python, npm):
        program.chmod(0o700)
    receipt = tmp_path / "port"
    monkeypatch.setenv("ALPHADIANA_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("ALPHACORE_GUI_FRONTEND_DIR", str(frontend))
    monkeypatch.setenv("ALPHADIANA_PYTHON", str(python))
    monkeypatch.setenv("ALPHADIANA_FRONTEND_PORT", "5173")
    monkeypatch.setenv("DASHBOARD_PORT_RECEIPT", str(receipt))
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    result = subprocess.run(["bash", str(launcher)], capture_output=True, text=True, timeout=15)
    assert "switched to 5174" in result.stderr
    assert receipt.read_text() == "5174"


def test_unused_default_vite_port_is_not_trusted(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHADIANA_FRONTEND_PORT", "5174")
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path)
    app.state.service.cancel_job = Mock(return_value={"status": "canceled"})
    with dashboard_client(app) as client:
        path = "/api/jobs/example/cancel"
        rejected = client.post(path, headers={"Origin": "http://localhost:5173"})
        assert rejected.status_code == 403
        assert rejected.headers.get("access-control-allow-origin") is None
        app.state.service.cancel_job.assert_not_called()
        assert client.post(path, headers={"Origin": "http://localhost:5174"}).status_code == 200
    app.state.service.cancel_job.assert_called_once_with(job_id="example")


def test_production_dashboard_has_no_implicit_vite_origin(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHADIANA_FRONTEND_PORT", raising=False)
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path)
    app.state.service.cancel_job = Mock(return_value={"status": "canceled"})
    app.state.service.probe_sandbox = AsyncMock(return_value={"ok": True})
    with dashboard_client(app) as client:
        headers = {"Origin": "http://localhost:5173"}
        assert client.post("/api/jobs/example/cancel", headers=headers).status_code == 403
        assert client.get("/api/sandboxes/example/probe", headers=headers).status_code == 403
        app.state.service.cancel_job.assert_not_called()
        app.state.service.probe_sandbox.assert_not_called()
        headers = {"Origin": "http://127.0.0.1:8000"}
        assert client.post("/api/jobs/example/cancel", headers=headers).status_code == 200
        assert client.get("/api/sandboxes/example/probe", headers=headers).status_code == 200
