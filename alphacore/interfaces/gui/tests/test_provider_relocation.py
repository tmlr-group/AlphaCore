"""Canonical providers win; broken dependencies cannot hide behind old APIs."""

from types import SimpleNamespace

import pytest
from alphacore_gui import providers as apollo_providers
from alphacore_gui.evaluation import providers as diana_providers
from alphacore_gui.evaluation.providers import load_diana
from alphacore_gui.providers import load_apollo


def provider(version=1):
    return SimpleNamespace(
        DASHBOARD_API_VERSION=version,
        DashboardService=lambda: None,
        DashboardError=ValueError,
        AnalysisJobs=lambda: None,
        default_dashboard_paths=lambda: None,
    )


def test_canonical_diana_provider_is_selected(monkeypatch):
    calls = []
    expected = provider()

    def load(name):
        calls.append(name)
        return expected

    monkeypatch.setattr(diana_providers, "import_module", load)
    assert load_diana() is expected
    assert calls == ["alphadiana.evaluation_service.api"]


@pytest.mark.parametrize(
    "missing", ["alphadiana.evaluation_service", "alphadiana.evaluation_service.api"]
)
def test_missing_canonical_diana_provider_is_rejected(monkeypatch, missing):
    calls = []
    expected = provider()

    def load(name):
        calls.append(name)
        if name == "alphadiana.evaluation_service.api":
            raise ModuleNotFoundError("historical provider", name=missing)
        return expected

    monkeypatch.setattr(diana_providers, "import_module", load)
    with pytest.raises(RuntimeError, match="compatible Diana"):
        load_diana()
    assert calls == ["alphadiana.evaluation_service.api"]


def test_broken_canonical_dependency_never_falls_back(monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        raise ModuleNotFoundError("broken selected dependency", name="scientific_dependency")

    monkeypatch.setattr(diana_providers, "import_module", load)
    with pytest.raises(RuntimeError, match="scientific_dependency"):
        load_diana()
    assert calls == ["alphadiana.evaluation_service.api"]


def test_incompatible_canonical_api_never_falls_back(monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        return provider(version=2)

    monkeypatch.setattr(diana_providers, "import_module", load)
    with pytest.raises(RuntimeError, match="API version 1"):
        load_diana()
    assert calls == ["alphadiana.evaluation_service.api"]


def test_apollo_requires_task_service(monkeypatch):
    calls = []
    expected = SimpleNamespace(
        WORKBENCH_API_VERSION=1,
        **{
            name: lambda: None
            for name in (
                "TaskService",
                "RequestError",
                "application_directory",
                "read_resource",
                "mutate_resource",
                "validate_mutation_route",
            )
        },
    )

    def load(name):
        calls.append(name)
        return expected

    monkeypatch.setattr(apollo_providers, "import_module", load)
    assert load_apollo() is expected
    assert calls == ["alphaapollo.task_service.api"]


def test_broken_apollo_dependency_does_not_select_old_service(monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        raise ModuleNotFoundError("broken dependency", name="scientific_dependency")

    monkeypatch.setattr(apollo_providers, "import_module", load)
    with pytest.raises(RuntimeError, match="scientific_dependency"):
        load_apollo()
    assert calls == ["alphaapollo.task_service.api"]


@pytest.mark.parametrize(
    "missing", ["alphaapollo", "alphaapollo.task_service", "alphaapollo.task_service.api"]
)
def test_missing_canonical_apollo_provider_is_rejected(monkeypatch, missing):
    calls = []

    def load(name):
        calls.append(name)
        raise ModuleNotFoundError(name=missing)

    monkeypatch.setattr(apollo_providers, "import_module", load)
    with pytest.raises(RuntimeError, match="compatible Apollo"):
        load_apollo()
    assert calls == ["alphaapollo.task_service.api"]


def test_hebe_api_is_resolved_before_run_admission(tmp_path):
    import pytest

    pytest.importorskip("alphahebe")
    from alphacore_gui.improvement import Improvement

    with pytest.raises(ValueError, match="existing Hebe run repository"):
        Improvement(tmp_path, "missing-run")
