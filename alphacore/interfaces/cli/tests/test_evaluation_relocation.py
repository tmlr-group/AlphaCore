"""Evaluate through canonical workflow ports without hiding provider failures."""

from types import SimpleNamespace

import pytest
from alphacore_cli.evaluation import _provider, single_rollout


def test_campaign_loads_canonical_provider(monkeypatch):
    calls = []
    expected = SimpleNamespace(CAMPAIGN_API_VERSION=1)

    def load(name):
        calls.append(name)
        return expected

    monkeypatch.setattr(_provider, "import_module", load)
    assert (
        _provider.require_diana(
            "alphadiana.workflows.campaign_api",
            "CAMPAIGN_API_VERSION",
        )
        is expected
    )
    assert calls == ["alphadiana.workflows.campaign_api"]


def test_canonical_workflow_missing_dependency_is_not_hidden(monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        raise ModuleNotFoundError("broken dependency", name="scientific_dependency")

    monkeypatch.setattr(_provider, "import_module", load)
    with pytest.raises(_provider.ProviderUnavailable, match="scientific_dependency"):
        _provider.require_diana(
            "alphadiana.workflows.campaign_api",
            "CAMPAIGN_API_VERSION",
        )
    assert calls == ["alphadiana.workflows.campaign_api"]


def test_single_rollout_keeps_arguments_and_version_gate(monkeypatch):
    calls = []
    observed = []

    def run(*args, **kwargs):
        observed.append((args, kwargs))
        return {"score": 1}

    def load(name):
        calls.append(name)
        if name == "alphadiana.command_api":
            return SimpleNamespace(COMMAND_API_VERSION=1)
        return SimpleNamespace(run_single=run)

    monkeypatch.setattr(_provider, "import_module", load)
    monkeypatch.setattr(single_rollout, "import_module", load)
    assert single_rollout.run_single("fixture.yaml", task_id="t") == {"score": 1}
    assert observed == [(("fixture.yaml",), {"task_id": "t"})]
    assert calls == ["alphadiana.command_api", "alphadiana.workflows.single_rollout"]


@pytest.mark.parametrize(
    "missing", ["alphadiana", "alphadiana.workflows", "alphadiana.workflows.campaign_api"]
)
def test_absent_canonical_workflow_is_not_replaced(monkeypatch, missing):
    calls = []

    def load(name):
        calls.append(name)
        raise ModuleNotFoundError(name=missing)

    monkeypatch.setattr(_provider, "import_module", load)
    with pytest.raises(_provider.ProviderUnavailable, match="compatible AlphaDiana"):
        _provider.require_diana("alphadiana.workflows.campaign_api", "CAMPAIGN_API_VERSION")
    assert calls == ["alphadiana.workflows.campaign_api"]
