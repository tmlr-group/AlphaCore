"""Run installed CLI and GUI wheels against an explicitly supplied local model.

This opt-in check retains all artifacts and owns only the two processes it starts.
It never downloads a model or contacts a paid provider.
"""

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import os
import selectors
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def stop(process, *, group=False):
    if process is not None and process.poll() is None:
        if group:
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            if group:
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            process.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--recipe", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--driver", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    import yaml

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = {"status": "started", "origins": {}, "processes": {}}
    server = gui = browser = None
    try:
        for module_name, distribution in (
            ("alphacore", "alphacore"),
            ("alphaapollo", "alphaapollo"),
            ("alphacore_cli", "alphacore-cli"),
            ("alphacore_gui", "alphacore-gui"),
        ):
            module = importlib.import_module(module_name)
            origin = Path(module.__file__).resolve()
            installed = importlib.metadata.distribution(distribution)
            expected = Path(installed.locate_file(f"{module_name}/__init__.py")).resolve()
            assert origin == expected and origin.is_relative_to(Path(sys.prefix).resolve())
            report["origins"][module_name] = {
                "path": str(origin),
                "version": installed.version,
                "installation": json.loads(installed.read_text("direct_url.json") or "null"),
            }
        recipe = yaml.safe_load(args.recipe.read_text())
        options = recipe["runtimes"]["solver"]["options"]["backend"]["options"]
        profile = options["local_profile"]
        model = args.model.resolve(strict=True)
        assert digest(model) == profile["artifact"]["sha256"], "Model checksum mismatch"
        report["model_sha256"] = profile["artifact"]["sha256"]
        version = subprocess.run(
            [str(args.server), "--version"], capture_output=True, text=True, check=True, timeout=20
        )
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        command = [
            str(args.server),
            "--model",
            str(model),
            "--alias",
            profile["served_model"],
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ctx-size",
            str(profile["context_tokens"]),
            "--parallel",
            "1",
            "--n-gpu-layers",
            "99",
            "--threads",
            "4",
            "--predict",
            "128",
            "--seed",
            "0",
            "--timeout",
            "60",
            "--no-webui",
            "--offline",
        ]
        with (output / "server.log").open("w") as log:
            server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, cwd=output)
        report["processes"]["server"] = {"pid": server.pid, "command": command}
        opener = build_opener(ProxyHandler({}))
        deadline = time.monotonic() + 60
        while True:
            assert server.poll() is None, "Model server exited; inspect server.log"
            try:
                with opener.open(base + "/health", timeout=2) as response:
                    assert response.status == 200
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Local model readiness timed out") from None
                time.sleep(0.1)
        with opener.open(base + "/props", timeout=3) as response:
            save(output / "server-properties.json", json.load(response))
        manifest = output / "server-manifest.json"
        save(
            manifest,
            {
                "pid": server.pid,
                "backend_version": version.stdout.strip(),
                "version_stderr": version.stderr,
                "binary_sha256": digest(args.server),
                "serving": base,
                "command": command,
                "loaded_weights_attestation": None,
            },
        )
        options["base_url"] = base + "/v1"
        profile.update(artifact_path=str(model), server_manifest=str(manifest))
        recipe["dataset"]["path"] = str(output / "single.jsonl")
        (output / "single.jsonl").write_text('{"id":"local","question":"2 + 3"}\n')
        recipe_path = output / "workflow.yaml"
        recipe_path.write_text(yaml.safe_dump(recipe, sort_keys=False))
        cli = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "alphacore_cli",
                "run",
                "--config",
                str(recipe_path),
                "--task-id",
                "installed-local-cli",
                "--problem",
                "What is 2 + 3? Reply with only the number.",
                "--output-dir",
                str(output / "cli-run"),
            ],
            cwd=output,
            text=True,
            capture_output=True,
            timeout=90,
        )
        (output / "cli.stdout").write_text(cli.stdout)
        (output / "cli.stderr").write_text(cli.stderr)
        assert cli.returncode == 0, "CLI failed; inspect cli.stderr"
        result = json.loads(cli.stdout)
        assert result["status"] == "completed" and result["final_answer"].strip() == "5"
        assert result["model_calls"] == 1 and result["tool_calls"] == 0
        assert result["prompt_tokens"] > 0 and result["completion_tokens"] > 0
        assert Path(result["trajectory_path"]).is_file()
        report["cli"] = result
        registry = output / "registry.json"
        save(
            registry,
            {
                "version": 1,
                "projects": [
                    {
                        "id": "local",
                        "name": "Installed local model",
                        "runs": [],
                        "profiles": [
                            {
                                "id": "qwen",
                                "name": "Local Qwen",
                                "recipe": str(recipe_path),
                                "artifact_path": str(model),
                                "server_manifest": str(manifest),
                            }
                        ],
                    }
                ],
            },
        )
        command = [
            sys.executable,
            "-I",
            "-m",
            "alphacore_gui",
            "--registry",
            str(registry),
            "--state",
            str(output / "gui-state"),
        ]
        with (output / "gui.stderr").open("w") as log:
            gui = subprocess.Popen(
                command, cwd=output, stdout=subprocess.PIPE, stderr=log, text=True
            )
        report["processes"]["gui"] = {"pid": gui.pid, "command": command}
        with selectors.DefaultSelector() as selector:
            selector.register(gui.stdout, selectors.EVENT_READ)
            assert selector.select(timeout=20), "GUI readiness timed out"
            readiness = json.loads(gui.stdout.readline())
        save(output / "gui-readiness.json", readiness)
        with (output / "browser.log").open("w") as log:
            browser = subprocess.Popen(
                [
                    str(args.node),
                    str(args.driver),
                    readiness["url"],
                    str(output / "browser"),
                    "wheel",
                ],
                cwd=output,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            browser.wait(timeout=200)
        assert browser.returncode == 0, "Browser failed; inspect browser.log"
        browser_report = json.loads((output / "browser" / "browser-report.json").read_text())
        assert browser_report["passed"] and len(browser_report["tasks"]) == 1
        task = browser_report["tasks"][0]
        assert task["status"] == "completed"
        assert "\n".join(row["text"] for row in task["evidence"]["outputs"]).strip() == "13"
        report["status"] = "passed"
    finally:
        stop(browser, group=True)
        stop(gui)
        stop(server)
        if report["status"] != "passed":
            report["status"] = "failed"
        for name, process in (("gui", gui), ("server", server)):
            if process is not None:
                report["processes"][name]["returncode"] = process.returncode
        save(output / "acceptance.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
