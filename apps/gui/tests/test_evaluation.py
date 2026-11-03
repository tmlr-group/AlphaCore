"""Core HTTP over real Diana state; constructed records require no model calls."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("alphadiana.dashboard.api")
from alphacore_gui.evaluation.app import create_app
from fastapi.testclient import TestClient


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
import alphadiana.dashboard.api as api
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
    with TestClient(app) as client, TestClient(other) as second_client:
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
    with TestClient(app) as client:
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
    with TestClient(app) as client:
        for path in ("/", "/runs/run"):
            assert client.get(path).text == (frontend / "index.html").read_text()
        assert client.get("/api/no-such-route").status_code == 404
        for asset in (frontend / "assets").iterdir():
            assert client.get(f"/assets/{asset.name}").content == asset.read_bytes()


def test_legacy_and_canonical_routes_keep_the_same_openapi_contract(tmp_path):
    from alphadiana.dashboard.backend import analysis_api, api
    from fastapi import FastAPI

    legacy = FastAPI()
    legacy.include_router(api.router)
    legacy.include_router(analysis_api.router)
    canonical = create_app(results_dir=tmp_path, configs_dir=tmp_path)
    old = legacy.openapi()
    new = canonical.openapi()
    for path, contract in old["paths"].items():
        assert new["paths"][path] == contract
    assert new["components"] == old["components"]
