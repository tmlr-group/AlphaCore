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


_SIGTERM_SCRIPT = r"""
import signal
import sys
import time
from pathlib import Path

import alphaapollo.workflows.run as provider
from alphacore_cli.workflow import main

config, marker, hook = sys.argv[1], Path(sys.argv[2]), sys.argv[3]


def terminated_while_running(config):
    try:
        print("running", flush=True)
        time.sleep(30)
    finally:
        # Cleanup that is still running when a second SIGTERM arrives.
        print("cleaning", flush=True)
        time.sleep(1.5)
        marker.write_text("cleaned")
    raise AssertionError("SIGTERM did not interrupt the running workflow")


hooks = []


def interrupt():
    hooks.append("interrupt")
    if hook == "raises":
        raise RuntimeError("provider hook failed")


provider.run = terminated_while_running
provider.interrupt_external_agents = interrupt
provider.clear_external_agent_interrupt = lambda: hooks.append("clear")
previous = signal.getsignal(signal.SIGTERM)
status = main(["--config", config])
assert signal.getsignal(signal.SIGTERM) is previous
# Worker-thread agents are interrupted once, and the flag is cleared afterwards.
assert hooks == ["interrupt", "clear"], hooks
sys.exit(status)
"""


@pytest.mark.parametrize("hook", ["ok", "raises"])
def test_sigterm_unwinds_the_running_workflow_and_ignores_a_second_one(
    ordinary_config, tmp_path, hook
):
    """SIGTERM runs Workflow cleanup; a repeated SIGTERM cannot abort that cleanup.

    A failing provider hook still terminates (143), not an ordinary failure (1).

    The command runs in a child process, so a regression terminates only that
    child rather than this test session.
    """

    import signal
    import subprocess
    import sys

    marker = tmp_path / "cleaned"
    child = subprocess.Popen(
        [sys.executable, "-c", _SIGTERM_SCRIPT, str(ordinary_config), str(marker), hook],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline() == "running\n"
        child.send_signal(signal.SIGTERM)
        assert child.stdout.readline() == "cleaning\n"
        child.send_signal(signal.SIGTERM)
        _, stderr = child.communicate(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    assert child.returncode == 128 + signal.SIGTERM
    assert "workflow terminated" in stderr
    assert marker.read_text() == "cleaned"
