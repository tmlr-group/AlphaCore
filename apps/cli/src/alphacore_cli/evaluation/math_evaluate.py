"""Evaluate saved math cases through the Diana bounded execution provider."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ._provider import parsed_provider


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, metavar="TASK")
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--program", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    provider = parsed_provider(
        parser, "alphadiana.benchmarks.command_api", "BENCHMARK_COMMAND_API_VERSION"
    )
    if args.task not in provider.MATH_OPTIMIZATION_TASKS:
        parser.error(f"unsupported task: {args.task!r}")
    report = provider.evaluate_math_files(args.task, args.cases, args.program, args.report)
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
