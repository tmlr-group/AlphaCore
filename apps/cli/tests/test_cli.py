import json
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from alphacore_cli import cli


def arguments(tmp_path):
    return [
        "run",
        "--config",
        str(tmp_path / "run.yaml"),
        "--task-id",
        "task-1",
        "--problem",
        "Public problem",
        "--output-dir",
        str(tmp_path / "result"),
    ]


@pytest.fixture
def provider(monkeypatch, tmp_path):
    control = SimpleNamespace(cancel=lambda: None)
    calls = []

    def execute(config, **kwargs):
        calls.append((config, kwargs))
        return SimpleNamespace(
            task_id=kwargs["task_id"],
            final_answer="42",
            status="completed",
            termination_reason=None,
            wall_seconds=0.1,
            model_calls=2,
            tool_calls=1,
            prompt_tokens=None,
            completion_tokens=None,
            trajectory_path=tmp_path / "trajectory.jsonl",
        )

    api = SimpleNamespace(
        EXECUTION_API_VERSION=1,
        RunControl=lambda: control,
        load_run_config=lambda path: {"config_path": str(path)},
        execute_problem=execute,
    )
    monkeypatch.setattr(cli.importlib, "import_module", lambda name: api)
    return api, control, calls


def test_run_uses_public_api_and_preserves_unknown_usage(provider, tmp_path, capsys):
    _, control, calls = provider
    assert cli.main(arguments(tmp_path)) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["final_answer"] == "42"
    assert summary["prompt_tokens"] is None
    assert summary["completion_tokens"] is None
    assert "workflow_result" not in summary
    config, kwargs = calls[0]
    assert config == {"config_path": str(tmp_path / "run.yaml")}
    assert kwargs == {
        "task_id": "task-1",
        "problem": "Public problem",
        "output_dir": tmp_path / "result",
        "control": control,
    }


def test_incomplete_execution_cannot_report_success(provider, tmp_path, capsys):
    api, _, _ = provider
    run = api.execute_problem

    def incomplete(config, **kwargs):
        result = run(config, **kwargs)
        result.status = "incomplete"
        result.termination_reason = "budget_exhausted"
        return result

    api.execute_problem = incomplete
    assert cli.main(arguments(tmp_path)) == 1
    assert json.loads(capsys.readouterr().out)["termination_reason"] == "budget_exhausted"


def test_invalid_configuration_is_reported_before_execution(provider, tmp_path, capsys):
    api, _, calls = provider

    def invalid(path):
        raise ValueError("Invalid workflow configuration")

    api.load_run_config = invalid
    assert cli.main(arguments(tmp_path)) == 2
    assert not calls
    assert "Invalid workflow" in capsys.readouterr().err


def test_backend_failure_cannot_emit_a_success_summary(provider, tmp_path, capsys):
    api, _, _ = provider

    def failed(config, **kwargs):
        raise RuntimeError("Provider unavailable during execution")

    api.execute_problem = failed
    assert cli.main(arguments(tmp_path)) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Provider unavailable" in captured.err


def test_missing_and_incompatible_provider_fail_before_output(tmp_path, monkeypatch, capsys):
    def missing(name):
        raise ModuleNotFoundError("No module named alphaapollo", name="alphaapollo")

    monkeypatch.setattr(cli.importlib, "import_module", missing)
    assert cli.main(arguments(tmp_path)) == 2
    assert "compatible AlphaApollo" in capsys.readouterr().err
    assert not (tmp_path / "result").exists()
    monkeypatch.setattr(
        cli.importlib, "import_module", lambda name: SimpleNamespace(EXECUTION_API_VERSION=2)
    )
    assert cli.main(arguments(tmp_path)) == 2
    assert "version 1" in capsys.readouterr().err


def test_backend_dependency_error_is_not_misreported_as_missing_provider(
    tmp_path, monkeypatch, capsys
):
    def missing(name):
        raise ModuleNotFoundError("No module named numpy", name="numpy")

    monkeypatch.setattr(cli.importlib, "import_module", missing)
    assert cli.main(arguments(tmp_path)) == 2
    assert "dependency 'numpy'" in capsys.readouterr().err


def test_interrupt_requests_cancel_and_restores_signal_handler(provider, tmp_path, capsys):
    api, control, _ = provider
    cancelled = []
    cleaned = []
    control.cancel = lambda: cancelled.append(True)

    def interrupted(config, **kwargs):
        try:
            signal.raise_signal(signal.SIGINT)
        finally:
            cleaned.append(True)

    api.execute_problem = interrupted
    previous = signal.getsignal(signal.SIGINT)
    assert cli.main(arguments(tmp_path)) == 130
    assert cancelled and all(cancelled)
    assert cleaned == [True]
    assert signal.getsignal(signal.SIGINT) is previous
    assert "interrupted" in capsys.readouterr().err


def test_help_and_import_work_without_any_backend():
    code = """
import importlib.abc
import sys
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'alphaapollo', 'alphadiana', 'alphahebe', 'alphacore'}:
            raise AssertionError('help imported backend: ' + fullname)
sys.meta_path.insert(0, Guard())
from alphacore_cli.cli import main
main(['--help'])
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], cwd=Path.home(), capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert "run" in result.stdout
