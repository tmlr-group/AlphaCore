"""Measure reproducible Core storage workloads without optional providers."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

from alphacore.hashing import file_sha256
from alphacore.storage import atomic_json, read_bytes


def measure(operation, *, count: int, repeats: int) -> dict:
    operation()
    samples = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        for _ in range(count):
            operation()
        samples.append((time.perf_counter_ns() - started) / count)
    return {
        "operations_per_sample": count,
        "ns_per_operation": samples,
        "median_ns_per_operation": statistics.median(samples),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New JSON report path.")
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 100:
        parser.error("--repeats must be from 1 to 100")
    if args.output.exists():
        parser.error("output must be a new file")
    with tempfile.TemporaryDirectory(prefix="alpha-storage-performance-") as workspace:
        root = Path(workspace).resolve(strict=True)
        content = bytes(range(256)) * 4096
        artifact = root / "artifact.bin"
        artifact.write_bytes(content)
        receipt = root / "receipt.json"
        data = {"sequence": 1, "artifact_sha256": hashlib.sha256(content).hexdigest()}
        assert file_sha256(artifact) == data["artifact_sha256"]
        assert read_bytes(root, artifact.name, limit=len(content)) == content
        operations = {
            "hash_1_mib": measure(lambda: file_sha256(artifact), count=30, repeats=args.repeats),
            "read_1_mib": measure(
                lambda: read_bytes(root, artifact.name, limit=len(content)),
                count=30,
                repeats=args.repeats,
            ),
            "atomic_receipt": measure(
                lambda: atomic_json(receipt, data), count=20, repeats=args.repeats
            ),
        }
        assert json.loads(receipt.read_text()) == data
    report = {
        "schema": "alphacore.storage-performance.v1",
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "alphacore": version("alphacore"),
        "input_sha256": data["artifact_sha256"],
        "warm_cache": True,
        "operations": operations,
    }
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
