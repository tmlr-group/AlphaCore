"""CLI presentation accepts declared continuous scores and nullable binary fields."""

from types import SimpleNamespace

import pytest
from alphacore_cli.evaluation import commands
from click.testing import CliRunner


@pytest.mark.parametrize("value", [None, 0.0, 0.4])
def test_continuous_run_has_named_metrics_and_no_accuracy(tmp_path, monkeypatch, value):
    config = tmp_path / "config.yaml"
    config.write_text("constructed")
    summary = SimpleNamespace(
        run_id="constructed",
        score_contract={"kind": "continuous", "primary_metric": "recall_at_budget"},
        mean_score=value,
        benchmark_metrics={}
        if value is None
        else {"recall_at_budget": {"mean": value}, "recall_at_fdr": {"mean": 0.6}},
        accuracy=None,
        pass_at_k=None,
        avg_at_k=None,
        completed=0 if value is None else 1,
        total_tasks=1,
        evaluation_metrics={},
    )
    provider = SimpleNamespace(
        load_config=lambda *a, **kw: SimpleNamespace(strict_report=False),
        run_experiment=lambda *a, **kw: summary,
    )
    monkeypatch.setattr(commands, "_command_api", lambda: provider)
    result = CliRunner().invoke(commands.main, ["run", str(config)])
    assert result.exit_code == 0, result.output
    assert "recall_at_budget" in result.output
    assert "Accuracy:" not in result.output and "Pass@" not in result.output
    assert ("not measured" in result.output) is (value is None)


def test_continuous_batch_does_not_format_nullable_accuracy(tmp_path, monkeypatch):
    config = tmp_path / "config.yaml"
    config.write_text("constructed")
    summary = SimpleNamespace(
        run_id="constructed",
        score_contract={"kind": "continuous", "primary_metric": "recall_at_budget"},
        mean_score=0.4,
        accuracy=None,
    )
    provider = SimpleNamespace(run_batch=lambda *a, **kw: [summary])
    monkeypatch.setattr(commands, "_command_api", lambda: provider)
    result = CliRunner().invoke(commands.main, ["batch", str(config)])
    assert result.exit_code == 0, result.output
    assert "recall_at_budget=0.4000" in result.output and "accuracy=" not in result.output
