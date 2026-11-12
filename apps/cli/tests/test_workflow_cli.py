"""Check the CLI route over the installed Apollo Workflow contract."""

import json

import pytest
from alphacore_cli.workflow import main


@pytest.fixture
def ordinary_config(tmp_path):
    pytest.importorskip("alphaapollo", reason="Requires the optional Apollo provider")
    dataset = tmp_path / "questions.jsonl"
    dataset.write_text('{"id":"question","problem":"1+1?"}\n', encoding="utf-8")
    recipe = {
        "version": 1,
        "workflow": {
            "version": 1,
            "name": "cli_fixture",
            "roles": [{"id": "solver", "target": "solver", "system_prompt": "Solve."}],
            "steps": [{"id": "solve", "kind": "agent", "role": "solver", "output": True}],
            "entry_step": "solve",
            "transitions": [],
        },
        "dataset": {
            "path": str(dataset),
            "format": "jsonl",
            "input_key": "problem",
            "id_key": "id",
        },
        "runtimes": {
            "solver": {
                "type": "alphaapollo",
                "options": {
                    "backend": {"type": "fake", "options": {"text": "2"}},
                    "model": "fake",
                    "sampling": {"temperature": 0.0, "max_tokens": 32},
                    "max_turns": 1,
                },
            }
        },
        "verifiers": {},
        "environment": {"type": "text_only", "options": {}},
        "output": {"directory": str(tmp_path / "configured"), "format": "jsonl"},
    }
    path = tmp_path / "recipe.json"
    path.write_text(json.dumps(recipe), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--shard", "broken"], "--shard expects I/N"),
        (["--shard", "0/2"], "require a repeated or scored workflow"),
        (["--reverse"], "require a repeated or scored workflow"),
    ],
)
def test_ordinary_workflow_rejects_unsupported_matrix_options(
    ordinary_config, capsys, options, message
):
    assert main(["--config", str(ordinary_config), *options]) == 2
    assert message in capsys.readouterr().err
    assert not (ordinary_config.parent / "configured").exists()


def test_ordinary_workflow_honors_output_override(ordinary_config, tmp_path):
    destination = tmp_path / "override"
    assert main(["--config", str(ordinary_config), "--workdir", str(destination)]) == 0
    rows = (destination / "workflow_results.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(row)["input_id"] for row in rows] == ["question"]
    assert not (tmp_path / "configured").exists()


def test_ordinary_workflow_passes_no_resume_to_the_provider(ordinary_config, monkeypatch):
    from importlib import import_module

    provider = import_module("alphaapollo.workflows.run")
    original = provider.run
    seen = []

    def observe(config):
        seen.append(config.execution.resume)
        return original(config)

    monkeypatch.setattr(provider, "run", observe)
    assert main(["--config", str(ordinary_config), "--no-resume"]) == 0
    assert seen == [False]
