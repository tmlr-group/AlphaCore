"""Validate the CLI wheel without installing a foundation or backend package."""

import os
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="alphacore-cli-wheel-") as temporary:
    outside = Path(temporary)
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(outside / "dist")],
        cwd=root,
        check=True,
    )
    (wheel,) = (outside / "dist").glob("*.whl")
    environment = outside / "environment"
    venv.create(environment, with_pip=True)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([str(python), "-m", "pip", "install", str(wheel)], cwd=outside, check=True)
    subprocess.run([str(python), "-m", "pip", "check"], cwd=outside, check=True)
    subprocess.run([str(python), "-I", "-m", "alphacore_cli", "--help"], cwd=outside, check=True)
    missing = subprocess.run(
        [
            str(python),
            "-I",
            "-m",
            "alphacore_cli",
            "run",
            "--config",
            "run.yaml",
            "--task-id",
            "example",
            "--problem",
            "Public problem",
            "--output-dir",
            "run",
        ],
        cwd=outside,
        capture_output=True,
        text=True,
    )
    assert missing.returncode == 2, missing
    assert "compatible AlphaApollo" in missing.stderr, missing.stderr
    assert not (outside / "run").exists()
    print("CLI wheel: isolated help, missing provider, and pip check passed.")
