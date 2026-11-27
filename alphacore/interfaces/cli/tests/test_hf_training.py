"""The interaction layer neither selects a trainer nor changes its configuration."""

import subprocess
import sys
from types import SimpleNamespace

import pytest
from alphacore_cli import _hebe_provider, hf_training


def test_import_does_not_load_training_dependencies():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import alphacore_cli.hf_training; "
            "assert not any(name.split('.')[0] in {'hydra','alphahebe','torch','ray','verl'} "
            "for name in sys.modules)",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr


def test_passes_exact_configuration_to_versioned_public_operation(monkeypatch):
    received = []
    config = object()
    result = object()

    def operation(value):
        received.append(value)
        return result

    provider = SimpleNamespace(IMPROVEMENT_SERVICE_API_VERSION=1, run_hf_training=operation)

    def load(name):
        assert name == "alphahebe.improvement_service.api"
        return provider

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    assert hf_training.main_entry(config) is result
    assert received == [config]


@pytest.mark.parametrize("version", [None, 2])
def test_rejects_incompatible_provider_before_training(monkeypatch, version):
    provider = SimpleNamespace(IMPROVEMENT_SERVICE_API_VERSION=version)
    monkeypatch.setattr(_hebe_provider, "import_module", lambda name: provider)
    with pytest.raises(RuntimeError, match="API version 1"):
        hf_training.main_entry(object())


def test_provider_failures_propagate(monkeypatch):
    error = RuntimeError("Training admission failed")

    def operation(config):
        raise error

    provider = SimpleNamespace(IMPROVEMENT_SERVICE_API_VERSION=1, run_hf_training=operation)
    monkeypatch.setattr(_hebe_provider, "import_module", lambda name: provider)
    with pytest.raises(RuntimeError) as caught:
        hf_training.main_entry(object())
    assert caught.value is error
