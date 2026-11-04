"""Public training dispatch contracts; these checks never claim GPU training."""

import argparse
import importlib
import subprocess
import sys
from types import SimpleNamespace

import pytest
from alphacore_cli import _hebe_provider


@pytest.mark.parametrize(
    "module_name",
    ["native_training", "off_policy", "pretraining", "checkpoint_mapping", "checkpoint_parity"],
)
def test_command_modules_are_import_safe(module_name):
    code = f"""
import importlib,sys
blocked = ('alphahebe','alphaapollo','alphadiana','torch','ray','verl','hydra')
class Block:
    def find_spec(self, name, *args):
        if name.split('.')[0] in blocked:
            raise AssertionError(name)
sys.meta_path.insert(0, Block())
importlib.import_module('alphacore_cli.{module_name}')
"""
    subprocess.run([sys.executable, "-I", "-c", code], check=True)


@pytest.mark.parametrize("historical", [False, True])
@pytest.mark.parametrize(
    "module_name,version,operation",
    [
        ("native_training", "NATIVE_TRAINING_API_VERSION", "run_native_training"),
        ("off_policy", "OFF_POLICY_TRAINING_API_VERSION", "main_entry"),
    ],
)
def test_training_dispatch_preserves_config_and_rejects_wrong_api(
    monkeypatch, module_name, version, operation, historical
):
    module = importlib.import_module("alphacore_cli." + module_name)
    config = {"nested": {"model": "explicit-fixture"}}
    received = []
    selected_version = version if historical else "IMPROVEMENT_SERVICE_API_VERSION"
    selected_operation = (
        operation if historical or module_name != "off_policy" else "run_off_policy"
    )
    provider = SimpleNamespace(
        **{selected_version: 1, selected_operation: lambda value: received.append(value) or "done"}
    )

    def load(name):
        if historical and name == "alphahebe.improvement_service.api":
            raise ModuleNotFoundError("Historical provider", name="alphahebe.improvement_service")
        return provider

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    assert module.main_entry(config) == "done"
    assert received[0] is config
    setattr(provider, selected_version, 2)
    with pytest.raises(RuntimeError, match="version 1"):
        module.main_entry(config)
    assert len(received) == 1


def test_pretraining_forwards_parser_and_initial_timestamp(monkeypatch):
    from alphacore_cli import pretraining

    received = {}

    def submit(**kwargs):
        received.update(kwargs)
        return "submitted"

    provider = SimpleNamespace(IMPROVEMENT_SERVICE_API_VERSION=1, run_pretraining=submit)
    monkeypatch.setattr(_hebe_provider, "import_module", lambda name: provider)
    assert pretraining.main_entry() == "submitted"
    assert received["extra_args_provider"] is pretraining.extra_args
    assert received["program_start_time"] == pretraining._PROGRAM_START_TIME
    parser = pretraining.extra_args(argparse.ArgumentParser())
    args = parser.parse_args(
        ["--arch", "custom:fixture:Model", "--dataset", "mock", "--diff-t-min", "0.2"]
    )
    assert args.arch == "custom:fixture:Model"
    assert args.dataset == "mock"
    assert args.diff_t_min == 0.2


@pytest.mark.parametrize("historical", [False, True])
def test_mapping_preserves_export_arguments(monkeypatch, historical):
    from alphacore_cli import checkpoint_mapping

    received = []

    class Converter:
        def export(self, *args, **kwargs):
            received.append((args, kwargs))

    def get_converter(name):
        return Converter() if name == "mapping" else None

    provider = SimpleNamespace(
        IMPROVEMENT_SERVICE_API_VERSION=1,
        get_converter=get_converter,
        get_checkpoint_converter=get_converter,
    )

    def load(name):
        if historical and name == "alphahebe.improvement_service.api":
            raise ModuleNotFoundError("Historical provider", name=name)
        assert name == (
            "alphahebe.integrations.megatron.converters"
            if historical
            else "alphahebe.improvement_service.api"
        )
        return provider

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    checkpoint_mapping.main(
        [
            "--mcore",
            "native",
            "--out",
            "export",
            "--mapping",
            "map.json",
            "--config",
            "config.json",
            "--num-layers",
            "7",
        ]
    )
    assert received == [
        (("native", "export"), {"mapping": "map.json", "config": "config.json", "num_layers": 7})
    ]


def test_no_parity_checks_is_nonzero_without_importing_backend(capsys):
    from alphacore_cli import checkpoint_parity

    with pytest.raises(SystemExit) as error:
        checkpoint_parity.main(["--skip-decoder", "--skip-causal-mlp"])
    assert error.value.code == 1
    assert "PARITY GATE: SKIP" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["checkpoint_mapping", "checkpoint_parity"])
def test_checkpoint_help_needs_no_training_backend(name):
    result = subprocess.run(
        [sys.executable, "-I", "-m", "alphacore_cli." + name, "--help"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
