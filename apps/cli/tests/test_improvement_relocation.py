"""Preserve old clients and fail closed for broken canonical improvement services."""

from types import SimpleNamespace

import pytest
from alphacore_cli import _hebe_provider, hf_training


@pytest.mark.parametrize("historical", [False, True])
def test_hf_dispatch_preserves_config_result_and_exception(monkeypatch, historical):
    calls = []
    received = []
    config, result = object(), object()
    failure = RuntimeError("Admission refused")

    def run(value):
        received.append(value)
        if len(received) > 1:
            raise failure
        return result

    provider = SimpleNamespace(
        IMPROVEMENT_SERVICE_API_VERSION=1,
        HF_TRAINING_API_VERSION=1,
        run_hf_training=run,
    )

    def load(name):
        calls.append(name)
        if historical and name == "alphahebe.improvement_service.api":
            raise ModuleNotFoundError("Historical provider", name="alphahebe.improvement_service")
        return provider

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    assert hf_training.main_entry(config) is result
    with pytest.raises(RuntimeError) as error:
        hf_training.main_entry(config)
    assert error.value is failure
    assert received == [config, config]
    expected = ["alphahebe.improvement_service.api"]
    if historical:
        expected.append("alphahebe.integrations.verl.hf_training")
    assert calls == expected * 2


@pytest.mark.parametrize("missing", ["scientific_dependency", "alphahebe.backends.verl"])
def test_canonical_dependency_failure_never_uses_legacy(monkeypatch, missing):
    calls = []
    failure = ModuleNotFoundError("Broken canonical provider", name=missing)

    def load(name):
        calls.append(name)
        raise failure

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    with pytest.raises(ModuleNotFoundError) as error:
        _hebe_provider.operation("run_off_policy")
    assert error.value is failure
    assert calls == ["alphahebe.improvement_service.api"]


@pytest.mark.parametrize("version", [None, 2])
def test_incompatible_service_refuses_operation_and_resource_query(monkeypatch, version):
    calls = []

    def load(name):
        calls.append(name)
        return SimpleNamespace(IMPROVEMENT_SERVICE_API_VERSION=version)

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    with pytest.raises(RuntimeError, match="API version 1"):
        _hebe_provider.operation("run_off_policy")
    with pytest.raises(RuntimeError, match="API version 1"):
        _hebe_provider.training_config_resource("off_policy")
    assert calls == ["alphahebe.improvement_service.api"] * 2


def test_missing_canonical_operation_never_selects_legacy(monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        return SimpleNamespace(IMPROVEMENT_SERVICE_API_VERSION=1)

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    with pytest.raises(AttributeError, match="run_off_policy"):
        _hebe_provider.operation("run_off_policy")
    assert calls == ["alphahebe.improvement_service.api"]


@pytest.mark.parametrize("historical", [False, True])
def test_resource_query_keeps_provider_authority_without_loading_trainer(monkeypatch, historical):
    observed = []

    def load(name):
        assert name == "alphahebe.improvement_service.api"
        if historical:
            raise ModuleNotFoundError("Historical provider", name=name)
        return SimpleNamespace(
            IMPROVEMENT_SERVICE_API_VERSION=1,
            training_config_resource=lambda profile: (
                observed.append(profile) or "pkg://fixture.configs"
            ),
        )

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    result = _hebe_provider.training_config_resource("hf")
    assert result == (
        "pkg://alphahebe.integrations.verl.configs" if historical else "pkg://fixture.configs"
    )
    assert observed == ([] if historical else ["hf"])
