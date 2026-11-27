"""CPU-only HTTP contracts over constructed saved Diana records."""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("alphadiana.evaluation_service.api")
from pathlib import Path

from alphadiana.analysis.workflow import WorkflowMetrics
from alphadiana.benchmarks.base import BenchmarkTask
from alphadiana.harness.base import AgentResponse
from alphadiana.results.artifacts import Artifacts
from alphadiana.results.store import ResultStore
from alphadiana.scorer.base import ScoreResult


def record(task="t", execution="e", correct=True, tokens=10):
    return {
        "task_id": task,
        "sample_index": 0,
        "problem": "Return 1",
        "predicted": "1",
        "correct": correct,
        "score": int(correct),
        "agent_name": "future_harness",
        "token_usage": {"prompt_tokens": tokens, "completion_tokens": tokens},
        "metadata": {
            "execution_id": execution,
            "workflow_observation": {
                "window_id": "w",
                "started_at": 0,
                "ended_at": 2,
                "duration_sec": 2,
            },
        },
    }


def source(tmp_path, records):
    path = tmp_path / "run.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in records))
    artifacts = Artifacts(path)
    artifacts.store.save_manifest(
        {
            "expected_sample_count": 1,
            "num_samples": 1,
            "workflow_windows": [
                {"window_id": "w", "cohort": [["t", 0]], "duration_sec": 4, "complete": True}
            ],
        }
    )
    return artifacts


def test_dashboard_matches_analysis_and_preserves_attempt_selection(tmp_path):
    from alphacore_gui.evaluation import api
    from alphadiana.evaluation_service.service import DashboardError, DashboardService
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    store = ResultStore(str(tmp_path), "dashboard")
    task = BenchmarkTask("t", "Return 1", "1")
    for answer in ("wrong", "1"):
        store.append(
            task,
            AgentResponse(answer),
            ScoreResult(answer == "1", int(answer == "1"), "1", answer),
        )
    artifacts = Artifacts(Path(store.path))
    app = FastAPI()
    service = DashboardService(tmp_path, tmp_path / "configs")
    app.include_router(api.create_router(service))
    app.add_exception_handler(
        DashboardError,
        lambda request, exc: JSONResponse({"detail": exc.detail}, status_code=exc.status_code),
    )
    try:
        with TestClient(app) as client:
            report = client.get("/api/runs/dashboard/workflow").json()
            assert report["tables"] == WorkflowMetrics().measure([artifacts]).tables
            first = artifacts.records(latest=False)[0]
            response = client.get(
                "/api/runs/dashboard/workflow/graph",
                params={
                    "task_id": "t",
                    "attempt_id": first["artifact_manifest"]["attempt_id"],
                },
            )
            assert response.status_code == 200
            assert (
                next(n for n in response.json()["nodes"] if n["id"] == "output")["content"]
                == "wrong"
            )
            assert (
                client.get(
                    "/api/runs/dashboard/workflow/graph",
                    params={"task_id": "t", "attempt_id": "missing"},
                ).status_code
                == 404
            )
    finally:
        service.close()


def test_graph_http_index_contract_and_damaged_evidence(tmp_path):
    from alphacore_gui.evaluation import api
    from alphadiana.evaluation_service.service import DashboardError, DashboardService
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    first, second = record(execution="first", correct=False), record(execution="second")
    first["predicted"] = "wrong"
    source(tmp_path, [first, second])
    app = FastAPI()
    service = DashboardService(tmp_path, tmp_path / "configs")
    app.include_router(api.create_router(service))
    app.add_exception_handler(
        DashboardError,
        lambda request, exc: JSONResponse({"detail": exc.detail}, status_code=exc.status_code),
    )
    try:
        client = TestClient(app)
        response = client.get(
            "/api/runs/run/workflow/graph", params={"task_id": "t", "execution_index": 0}
        )
        assert response.status_code == 200
        assert response.json()["identity"]["execution_id"] == "first"
        assert (
            client.get(
                "/api/runs/run/workflow/graph", params={"task_id": "t", "execution_index": -1}
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/api/runs/run/workflow/graph", params={"task_id": "t", "execution_index": 10}
            ).status_code
            == 404
        )
    finally:
        service.close()


@pytest.mark.parametrize(
    "path", ["/api/runs/run/workflow", "/api/runs/run/workflow/graph?task_id=t"]
)
def test_older_provider_reports_unavailable_workflow_capability(path):
    from types import SimpleNamespace

    from alphacore_gui.evaluation.api import create_router
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(create_router(SimpleNamespace()))
    with TestClient(app) as client:
        response = client.get(path)
    assert response.status_code == 501
    assert "Installed Diana provider does not support workflow" in response.json()["detail"]
