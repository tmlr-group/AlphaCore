"""Evaluation presentation loads only the selected, compatible Diana provider."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from alphacore_cli.evaluation import _provider, commands
from click.testing import CliRunner

MODULES = (
    "commands",
    "campaign",
    "single_rollout",
    "measurement_data",
    "measurement_evaluation",
    "measurement_calibration",
    "bio_perturbhd",
    "bio_snapshot",
    "data",
    "analysis_action_space",
    "analysis_behavior_insights",
    "analysis_gpqa_trajectories",
    "math_pack",
    "math_evaluate",
    "evox_catalog",
)


@pytest.mark.parametrize("module", MODULES)
def test_help_does_not_import_optional_evaluation_backend(module, tmp_path):
    source = Path(__file__).resolve().parents[1] / "src"
    script = f"""
import importlib, importlib.abc, sys
sys.path.insert(0, {str(source)!r})
class RefuseBackend(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.startswith(('alphadiana', 'alphaapollo', 'alphahebe')):
            raise AssertionError('help imported backend: ' + fullname)
sys.meta_path.insert(0, RefuseBackend())
module = importlib.import_module('alphacore_cli.evaluation.{module}')
try:
    module.main(['--help'])
except SystemExit as error:
    assert error.code == 0
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script], cwd=tmp_path, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "usage" in result.stdout.lower()


def test_missing_provider_error_is_actionable(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError("missing", name="alphadiana")

    monkeypatch.setattr(_provider, "import_module", missing)
    with pytest.raises(_provider.ProviderUnavailable, match="validated system combination"):
        _provider.require_diana("alphadiana.command_api", "COMMAND_API_VERSION")
    result = CliRunner().invoke(commands.main, ["list-benchmarks"])
    assert result.exit_code == 1
    assert "compatible AlphaDiana" in result.output


def test_nested_dependency_error_is_not_misreported_as_missing_provider(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError("missing", name="scientific_dependency")

    monkeypatch.setattr(_provider, "import_module", missing)
    with pytest.raises(_provider.ProviderUnavailable, match="scientific_dependency"):
        _provider.require_diana("alphadiana.command_api", "COMMAND_API_VERSION")


def test_incompatible_provider_version_is_refused(monkeypatch):
    monkeypatch.setattr(
        _provider, "import_module", lambda name: SimpleNamespace(COMMAND_API_VERSION=2)
    )
    with pytest.raises(_provider.ProviderUnavailable, match="API version 1"):
        _provider.require_diana("alphadiana.command_api", "COMMAND_API_VERSION")


def test_single_rollout_preserves_structured_error_and_output(tmp_path, monkeypatch, capsys):
    from alphacore_cli.evaluation import single_rollout

    def fail(*args, **kwargs):
        raise ValueError("fixture failure")

    monkeypatch.setattr(single_rollout, "run_single", fail)
    output = tmp_path / "nested" / "result.json"
    assert single_rollout.main(["fixture.yaml", "--output", str(output)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result == {"status": "error", "error_type": "ValueError", "error": "fixture failure"}
    assert json.loads(output.read_text()) == result


def test_bio_snapshot_preserves_unsupported_status(monkeypatch, capsys):
    from alphacore_cli.evaluation import bio_snapshot

    class Unsupported(ValueError):
        code = "empty_capture_unsupported"

    def build(*args, **kwargs):
        raise Unsupported()

    fake = SimpleNamespace(EmptyCaptureUnsupported=Unsupported, build_snapshot_files=build)
    monkeypatch.setattr(bio_snapshot, "parsed_provider", lambda *args: fake)
    assert bio_snapshot.main(["--candidate", "fixture", "--out", "unused.jsonl"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == Unsupported.code


def test_measurement_price_pair_is_checked_before_evaluation(monkeypatch):
    from alphacore_cli.evaluation import measurement_evaluation

    fake = SimpleNamespace(
        evaluate_from_files=lambda **kwargs: pytest.fail("invalid pricing dispatched")
    )
    monkeypatch.setattr(measurement_evaluation, "parsed_provider", lambda *args: fake)
    with pytest.raises(SystemExit) as error:
        measurement_evaluation.main(
            [
                "--dataset",
                "unused",
                "--results",
                "unused",
                "--output",
                "unused",
                "--input-cost-per-million",
                "1",
            ]
        )
    assert error.value.code == 2
