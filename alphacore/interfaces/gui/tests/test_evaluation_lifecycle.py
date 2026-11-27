"""The HTTP app drains every owned provider on shutdown and failed assembly."""

import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
from alphacore_gui.evaluation import app as module
from fastapi import APIRouter
from fastapi.testclient import TestClient


def provider(monkeypatch, tmp_path, *, legacy=False, fail_analysis=False, fail_close=False):
    calls = []

    def close_service():
        calls.append("service")

    def close_analyses():
        calls.append("analyses")
        if fail_close:
            raise OSError("analysis cleanup failed")

    def analysis_jobs(root):
        if fail_analysis:
            raise OSError("analysis construction failed")
        return SimpleNamespace(close=close_analyses)

    service = SimpleNamespace() if legacy else SimpleNamespace(close=close_service)
    monkeypatch.setattr(
        module,
        "load_diana",
        lambda: SimpleNamespace(
            DashboardService=lambda *args, **kwargs: service,
            AnalysisJobs=analysis_jobs,
            DashboardError=ValueError,
            default_dashboard_paths=lambda: (tmp_path, tmp_path),
        ),
    )
    for name in ("api", "analysis_api"):
        monkeypatch.setitem(
            sys.modules,
            "alphacore_gui.evaluation." + name,
            SimpleNamespace(create_router=lambda _: APIRouter()),
        )
    return calls


@pytest.mark.parametrize(
    "legacy, expected", [(False, ["analyses", "service"]), (True, ["analyses"])]
)
def test_shutdown_closes_each_supported_provider_once(monkeypatch, tmp_path, legacy, expected):
    calls = provider(monkeypatch, tmp_path, legacy=legacy)
    app = module.create_app(frontend_dir=tmp_path)
    assert calls == []
    with TestClient(app):
        assert calls == []
    assert calls == expected


def test_analysis_cleanup_failure_still_drains_service(monkeypatch, tmp_path):
    calls = provider(monkeypatch, tmp_path, fail_close=True)
    with pytest.raises(OSError, match="analysis cleanup failed"):
        with TestClient(module.create_app(frontend_dir=tmp_path)):
            pass
    assert calls == ["analyses", "service"]


def test_analysis_construction_failure_releases_service(monkeypatch, tmp_path):
    calls = provider(monkeypatch, tmp_path, fail_analysis=True)
    with pytest.raises(OSError, match="analysis construction failed"):
        module.create_app(frontend_dir=tmp_path)
    assert calls == ["service"]


def test_route_construction_failure_closes_both_providers(monkeypatch, tmp_path):
    calls = provider(monkeypatch, tmp_path)

    def fail(_):
        raise ValueError("route construction failed")

    monkeypatch.setitem(
        sys.modules, "alphacore_gui.evaluation.api", SimpleNamespace(create_router=fail)
    )
    with pytest.raises(ValueError, match="route construction failed"):
        module.create_app(frontend_dir=tmp_path)
    assert calls == ["analyses", "service"]


def test_request_owner_exception_still_closes_both_providers(monkeypatch, tmp_path):
    calls = provider(monkeypatch, tmp_path)
    with pytest.raises(RuntimeError, match="caller failed"):
        with TestClient(module.create_app(frontend_dir=tmp_path)):
            raise RuntimeError("caller failed")
    assert calls == ["analyses", "service"]
