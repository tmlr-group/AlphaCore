"""Canonical providers win; broken dependencies cannot hide behind old APIs."""

from types import SimpleNamespace

import pytest
from alphacore_gui import _provider_import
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

    monkeypatch.setattr(_provider_import, "import_module", load)
    assert load_diana() is expected
    assert calls == ["alphadiana.evaluation_service.api"]


@pytest.mark.parametrize(
    "missing", ["alphadiana.evaluation_service", "alphadiana.evaluation_service.api"]
)
def test_old_installed_diana_provider_is_retained(monkeypatch, missing):
    calls = []
    expected = provider()

    def load(name):
        calls.append(name)
        if name == "alphadiana.evaluation_service.api":
            raise ModuleNotFoundError("historical provider", name=missing)
        return expected

    monkeypatch.setattr(_provider_import, "import_module", load)
    assert load_diana() is expected
    assert calls == ["alphadiana.evaluation_service.api", "alphadiana.dashboard.api"]


def test_broken_canonical_dependency_never_falls_back(monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        raise ModuleNotFoundError("broken selected dependency", name="scientific_dependency")

    monkeypatch.setattr(_provider_import, "import_module", load)
    with pytest.raises(RuntimeError, match="scientific_dependency"):
        load_diana()
    assert calls == ["alphadiana.evaluation_service.api"]


def test_incompatible_canonical_api_never_falls_back(monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        return provider(version=2)

    monkeypatch.setattr(_provider_import, "import_module", load)
    with pytest.raises(RuntimeError, match="API version 1"):
        load_diana()
    assert calls == ["alphadiana.evaluation_service.api"]


@pytest.mark.parametrize("historical", [False, True])
def test_apollo_prefers_task_service_with_historical_support(monkeypatch, historical):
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
        if historical and name == "alphaapollo.task_service.api":
            raise ModuleNotFoundError("historical provider", name="alphaapollo.task_service")
        return expected

    monkeypatch.setattr(_provider_import, "import_module", load)
    assert load_apollo() is expected
    assert calls == ["alphaapollo.task_service.api"] + (
        ["alphaapollo.workbench.api"] if historical else []
    )


def test_broken_apollo_dependency_does_not_select_old_service(monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        raise ModuleNotFoundError("broken dependency", name="scientific_dependency")

    monkeypatch.setattr(_provider_import, "import_module", load)
    with pytest.raises(RuntimeError, match="scientific_dependency"):
        load_apollo()
    assert calls == ["alphaapollo.task_service.api"]
