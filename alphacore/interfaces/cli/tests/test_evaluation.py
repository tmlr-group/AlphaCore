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
    "measurement_report",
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


@pytest.mark.parametrize("answered,timed_out,scorable", [(1, 0, 1), (0, 1, 1), (1, 1, 2)])
def test_compute_shows_response_counts(tmp_path, monkeypatch, answered, timed_out, scorable):
    path = tmp_path / "config.yaml"
    path.write_text("agent: {}\n")
    summary = SimpleNamespace(
        run_id="counts",
        accuracy=0.0,
        mean_score=0.0,
        samples_independent=True,
        num_samples=1,
        pass_at_k=0.0,
        avg_at_k=0.0,
        completed=scorable,
        total_tasks=scorable,
        answered=answered,
        timed_out=timed_out,
        valid_scored=scorable,
        evaluation_metrics={},
    )
    provider = SimpleNamespace(
        load_config=lambda *_, **__: SimpleNamespace(strict_report=False),
        run_experiment=lambda *_, **__: summary,
    )
    monkeypatch.setattr(commands, "_command_api", lambda: provider)
    result = CliRunner().invoke(commands.main, ["compute", str(path)])
    assert result.exit_code == 0, result.output
    assert f"Answered: {answered} samples" in result.output
    assert f"Timed out: {timed_out} samples" in result.output
    assert f"Scorable: {scorable} samples" in result.output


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
    from alphacore_cli.evaluation import measurement_report

    fake = SimpleNamespace(
        evaluate_from_files=lambda **kwargs: pytest.fail("invalid pricing dispatched")
    )
    monkeypatch.setattr(measurement_report, "parsed_provider", lambda *args: fake)
    with pytest.raises(SystemExit) as error:
        measurement_report.main(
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


def test_prepare_agent_delegates_to_diana_provider(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text("agent: {}\n")
    calls = []
    provider = SimpleNamespace(
        load_config=lambda *args, **kwargs: "resolved-config",
        prepare_agent=lambda config, **kwargs: (
            calls.append((config, kwargs)) or {"actual_version": "1.3.2"}
        ),
    )
    monkeypatch.setattr(commands, "_command_api", lambda: provider)
    result = CliRunner().invoke(
        commands.main, ["prepare-agent", str(path), "--cache-dir", str(tmp_path / "cache")]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"actual_version": "1.3.2"}
    assert calls == [("resolved-config", {"cache_dir": str(tmp_path / "cache"), "timeout": 600.0})]


def test_prepare_agent_rejects_old_provider_without_allocating(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text("agent: {}\n")
    monkeypatch.setattr(commands, "_command_api", lambda: SimpleNamespace())
    result = CliRunner().invoke(
        commands.main, ["prepare-agent", str(path), "--cache-dir", str(tmp_path / "cache")]
    )
    assert result.exit_code == 1
    assert "does not support agent preparation" in result.output
    assert not (tmp_path / "cache").exists()


@pytest.mark.parametrize("command", ["campaign-plan", "campaign-run"])
def test_versioned_campaign_commands_delegate(tmp_path, monkeypatch, command):
    manifest = tmp_path / "campaign.yaml"
    manifest.write_text("schema_version: 1\n")
    saved, executed = [], []
    plan = SimpleNamespace(
        save=lambda path: saved.append(path), summary=lambda: {"expected_samples": 1200}
    )
    provider = SimpleNamespace(
        plan_campaign=lambda path: executed.append((path, "plan")) or plan,
        run_campaign=lambda path, **kwargs: (
            executed.append((path, kwargs)) or {"expected_samples": 1200}
        ),
    )
    monkeypatch.setattr(commands, "_command_api", lambda: provider)
    output = tmp_path / "plan.json"
    args = [command, str(manifest)]
    args.extend(["--output", str(output)] if command == "campaign-plan" else ["--frozen"])
    result = CliRunner().invoke(commands.main, args)
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"expected_samples": 1200}
    if command == "campaign-plan":
        assert saved == [str(output)]
        assert executed == [(str(manifest), "plan")]
    else:
        assert not saved
        assert executed == [(str(manifest), {"frozen": True})]


@pytest.mark.parametrize("command", ["campaign-plan", "campaign-run"])
def test_versioned_campaign_commands_refuse_old_provider(tmp_path, monkeypatch, command):
    manifest = tmp_path / "campaign.yaml"
    manifest.write_text("schema_version: 1\n")
    monkeypatch.setattr(commands, "_command_api", lambda: SimpleNamespace())
    result = CliRunner().invoke(commands.main, [command, str(manifest)])
    assert result.exit_code == 1
    assert "does not support versioned campaigns" in result.output


def test_campaign_provider_failure_is_nonzero(tmp_path, monkeypatch):
    manifest = tmp_path / "campaign.yaml"
    manifest.write_text("schema_version: 1\n")

    def fail(*args, **kwargs):
        raise ValueError("changed runtime identity")

    monkeypatch.setattr(commands, "_command_api", lambda: SimpleNamespace(run_campaign=fail))
    result = CliRunner().invoke(commands.main, ["campaign-run", str(manifest)])
    assert result.exit_code == 1
    assert "changed runtime identity" in result.output
