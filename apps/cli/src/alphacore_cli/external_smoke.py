#!/usr/bin/env python3
# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Run one task through external coding agents and compare their results."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parse_arguments(argv)
    from alphaapollo.reasoning.runtime.external.smoke import (
        EXPECTED_ANSWER,
        UnknownAgentError,
        run_comparison,
    )

    selected = [name.strip() for name in arguments.agents.split(",") if name.strip()]
    try:
        rows = run_comparison(
            selected,
            timeout_s=arguments.timeout,
            out=arguments.out,
            bridged=arguments.bridged,
            progress=print,
        )
    except UnknownAgentError as error:
        print(str(error), file=sys.stderr)
        return 2
    _print_table(rows, EXPECTED_ANSWER)
    failures = [row for row in rows if row["status"] != "ok"]
    if failures:
        print(f"\n{len(failures)} of {len(rows)} agent(s) did not produce a usable result.")
        return 1
    return 0


def _print_table(rows: Sequence[dict[str, Any]], expected_answer: str) -> None:
    print()
    header = (
        f"{'agent':<14}{'status':<15}{'turns':>6}{'tools':>7}{'correct':>9}{'sec':>7}  "
        f"{'via':<26}final line"
    )
    print(header)
    print("-" * len(header))
    for row in rows:
        if row["status"] in {"missing_cli", "error"}:
            print(
                f"{row['agent']:<14}{row['status']:<15}{'-':>6}{'-':>7}{'-':>9}{'-':>7}  "
                f"{'-':<26}{row.get('detail', '')[:60]}"
            )
            continue
        print(
            f"{row['agent']:<14}{row['status']:<15}{row['turns']:>6}{row['tool_calls']:>7}"
            f"{str(row['correct']):>9}{row['seconds']:>7}  {row['via'][:24]:<26}{row['final_line']}"
        )
    print()
    print(f"expected answer: {expected_answer} (compared after the run, never shown to an agent)")
    trainable = [row["agent"] for row in rows if row.get("trainable")]
    if trainable:
        print(f"WARNING: {trainable} reported trainable turns; external text must never be.")
    else:
        print("all external turns are correctly marked non-trainable")


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m alphaapollo.reasoning.runtime.external.smoke",
        description="Run one task through several external coding agents and compare them.",
    )
    parser.add_argument(
        "--agents",
        default="claude_code,codex",
        help="comma-separated agents to run",
    )
    parser.add_argument("--timeout", type=float, default=300.0, help="per-agent timeout in seconds")
    parser.add_argument(
        "--bridged",
        action="store_true",
        help="give each agent AlphaApollo's tools over MCP instead of its own",
    )
    parser.add_argument(
        "--out", type=Path, default=None, help="directory for per-agent trajectory summaries"
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
