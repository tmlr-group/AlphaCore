"""Tests for the workflow trajectory visualizer."""

from __future__ import annotations

import json
from pathlib import Path

from alphacore_cli.trajectory_viewer import main, render_verifier_panel


def test_visualize_cli_renders_a_workflow_run(tmp_path: Path, capsys) -> None:
    run_dir = tmp_path / "run"
    cell_dir = run_dir / "vanilla" / "p0000" / "sample-000"
    canonical_dir = cell_dir / "canonical"
    canonical_dir.mkdir(parents=True)

    trajectory = {
        "task_id": "p0000:branch-0:solve:iteration-1",
        "turns": [],
        "termination_reason": "completed",
    }
    (canonical_dir / "trajectories.jsonl").write_text(
        json.dumps(trajectory) + "\n",
        encoding="utf-8",
    )
    (cell_dir / "result.json").write_text(
        json.dumps({"correct": True, "final_answer": "42"}),
        encoding="utf-8",
    )

    output = tmp_path / "viewer.html"

    assert main([str(run_dir), "-o", str(output)]) == 0

    rendered = output.read_text(encoding="utf-8")
    assert "AlphaApollo &mdash; Complete Interaction Trajectories" in rendered
    assert "p0000" in rendered
    assert "solve" in rendered
    assert "42" in rendered
    assert "p0002" not in rendered
    assert "No trajectories on disk" not in rendered
    assert "wrote" in capsys.readouterr().out


def test_verifier_panel_distinguishes_parsed_and_malformed_verdicts() -> None:
    recorded = {"verdict": "inconclusive"}
    valid = render_verifier_panel({"final_text": '{"verdict": "pass"}'}, recorded, None)
    assert "Verifier verdict differs from the recorded verdict." in valid
    assert "failed to parse" not in valid

    malformed = render_verifier_panel(
        {"final_text": r'{"verdict": "pass", "reason": "\le"}'}, recorded, None
    )
    assert "The displayed verifier JSON failed to parse." in malformed
    assert "first invalid escape" in malformed
