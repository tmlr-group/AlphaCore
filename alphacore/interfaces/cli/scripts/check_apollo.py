"""Exercise an installed CLI and Apollo's real workflow outside both checkouts.

Install the exact candidate wheels before running this script. The fake model
is Apollo's existing transport fixture; no provider, runner, or CLI seam is
replaced. This check does not establish live-model quality or sandbox isolation.
"""

import importlib
import importlib.metadata
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    identities = {}
    for package, distribution in (
        ("alphacore", "alphacore"),
        ("alphaapollo", "alphaapollo"),
        ("alphacore_cli", "alphacore-cli"),
    ):
        module = importlib.import_module(package)
        installed = importlib.metadata.distribution(distribution)
        origin = Path(module.__file__).resolve()
        expected = Path(installed.locate_file(f"{package}/__init__.py")).resolve()
        if origin != expected or not origin.is_relative_to(Path(sys.prefix).resolve()):
            raise AssertionError(f"{package} must be installed from its candidate wheel: {origin}")
        identities[package] = {"version": installed.version, "origin": str(origin)}

    from alphacore.security.package_verification import component_identity

    identities["foundation"] = component_identity()
    with tempfile.TemporaryDirectory(prefix="alpha-cli-apollo-") as temporary:
        outside = Path(temporary)
        config = {
            "version": 1,
            "workflow": {
                "version": 1,
                "name": "installed-public-run",
                "roles": [{"id": "solver", "target": "solver", "system_prompt": "Solve."}],
                "steps": [{"id": "solve", "kind": "agent", "role": "solver", "output": True}],
                "entry_step": "solve",
                "transitions": [],
            },
            "dataset": {
                "path": "absent-private-dataset.jsonl",
                "format": "jsonl",
                "input_key": "question",
                "id_key": "task_id",
            },
            "runtimes": {
                "solver": {
                    "type": "alphaapollo",
                    "options": {
                        "backend": {"type": "fake", "options": {}},
                        "model": "offline-model",
                        "sampling": {"temperature": 0.0, "max_tokens": 64},
                        "max_turns": 1,
                    },
                }
            },
            "verifiers": {},
            "environment": {"type": "text_only", "options": {}},
            "output": {"directory": str(outside / "unused"), "format": "jsonl"},
        }
        config_path = outside / "run.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        command = [
            sys.executable,
            "-I",
            "-m",
            "alphacore_cli",
            "run",
            "--config",
            str(config_path),
            "--task-id",
            "public-only",
            "--problem",
            "What is 1+1?",
            "--output-dir",
            str(outside / "run"),
        ]
        run = subprocess.run(command, cwd=outside, capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stdout + run.stderr
        result = json.loads(run.stdout)
        assert result["task_id"] == "public-only"
        assert result["status"] == "completed"
        assert result["final_answer"] == "fake response: What is 1+1?"
        assert result["model_calls"] == 1 and result["tool_calls"] == 0
        assert result["prompt_tokens"] > 0 and result["completion_tokens"] > 0
        trajectory_path = Path(result["trajectory_path"])
        original = trajectory_path.read_bytes()
        trajectory = json.loads(original)
        assert (
            trajectory["turns"][0]["generation_request"]["messages"][-1]["content"]
            == "What is 1+1?"
        )
        assert not (outside / "unused").exists()
        assert not (outside / "absent-private-dataset.jsonl").exists()

        replay = subprocess.run(command, cwd=outside, capture_output=True, text=True, timeout=30)
        assert replay.returncode == 1 and "empty directory" in replay.stderr, replay
        assert trajectory_path.read_bytes() == original

        forbidden = """
import importlib.abc, runpy, sys
class Forbid(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'alphadiana', 'alphahebe'}:
            raise AssertionError('Pure execution imported ' + fullname)
sys.meta_path.insert(0, Forbid())
sys.argv = ['alpha', *sys.argv[1:]]
runpy.run_module('alphacore_cli', run_name='__main__')
"""
        isolated = [sys.executable, "-I", "-c", forbidden, *command[4:]]
        isolated[-1] = str(outside / "isolated")
        run = subprocess.run(isolated, cwd=outside, capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stdout + run.stderr
        assert json.loads(run.stdout)["final_answer"] == result["final_answer"]
    print(json.dumps({"checks": "passed", "installed": identities}, indent=2))


if __name__ == "__main__":
    main()
