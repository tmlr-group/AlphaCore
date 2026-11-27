"""Exercise installed evaluation wheels, Chrome, real exports and restart.

Run with the isolated Python that contains the candidate wheels. The constructed
saved run is local and no model, judge, or external sandbox is contacted.
"""

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import os
import signal
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


def stop(process):
    if process is None:
        return None
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
            raise AssertionError("Evaluation server did not shut down gracefully")
    return process.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--driver", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = {"status": "started", "packages": {}, "server_exits": []}
    server = browser = None
    try:
        from alphacore.security.package_verification import measure_package

        for name, distribution in (
            ("alphacore", "alphacore"),
            ("alphadiana", "alphadiana"),
            ("alphacore_gui", "alphacore-gui"),
        ):
            module = importlib.import_module(name)
            origin = Path(module.__file__).resolve()
            assert origin.is_relative_to(Path(sys.prefix).resolve()), origin
            report["packages"][name] = measure_package(module, distribution)
        results = output / "results"
        results.mkdir()
        source = results / "fixture-run.jsonl"
        source.write_text(
            json.dumps(
                {
                    "task_id": "t",
                    "sample_index": 0,
                    "correct": True,
                    "score": 1,
                    "token_usage": {"completion_tokens": 16},
                    "wall_time_sec": 2,
                }
            )
            + "\n"
        )
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        opener = build_opener(ProxyHandler({}))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        command = [
            sys.executable,
            "-I",
            "-m",
            "alphacore_gui.evaluation",
            "--port",
            str(port),
            "--results-dir",
            str(results),
            "--configs-dir",
            str(output / "configs"),
        ]
        for mode in ("create", "reopen"):
            with (output / f"server-{mode}.log").open("w") as log:
                server = subprocess.Popen(
                    command,
                    cwd=output,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                deadline = time.monotonic() + 20
                while True:
                    assert server.poll() is None, "Evaluation server exited during startup"
                    try:
                        with opener.open(url + "/api/runs", timeout=1) as response:
                            assert response.status == 200
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("Evaluation server did not become ready")
                        time.sleep(0.05)
                browser = subprocess.Popen(
                    [
                        str(args.node),
                        str(args.driver.resolve()),
                        url,
                        str(output / "browser"),
                        mode,
                    ],
                    cwd=output,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                assert browser.wait(timeout=100) == 0, f"Browser {mode} failed; see {log.name}"
                browser = None
                report["server_exits"].append(stop(server))
                assert server.returncode in (0, -signal.SIGTERM), "Server shutdown failed"
                server = None
            assert "Application shutdown complete" in (output / f"server-{mode}.log").read_text()
        created = json.loads((output / "browser/create.json").read_text())
        reopened = json.loads((output / "browser/reopen.json").read_text())
        assert created["job_id"] == reopened["job_id"]
        assert created["outputs"] == reopened["outputs"]
        assert before == hashlib.sha256(source.read_bytes()).hexdigest()
        for mode in ("create", "reopen"):
            with zipfile.ZipFile(output / f"browser/{mode}.zip") as archive:
                assert json.loads(archive.read("report.json")) == created["outputs"]["report"]
        assert len(list((results / ".analyses").glob("*/status.json"))) == 1
        report.update(
            status="passed",
            source_sha256=before,
            job_id=created["job_id"],
            browser=created["browser"],
        )
    except BaseException as error:
        report.update(status="failed", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        for process in (browser, server):
            if process is not None and process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
