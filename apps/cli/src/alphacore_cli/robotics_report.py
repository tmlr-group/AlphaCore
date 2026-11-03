"""Reconstruct a Robotics report from persisted evidence without execution."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    """Rebuild a Robotics report from saved evidence without execution resources."""
    parser = argparse.ArgumentParser(
        prog="python -m alphaapollo.workflows.robotics report",
        description="Rebuild a Robotics evaluation report from persisted evidence.",
    )
    parser.add_argument("run_directory", type=Path)
    parser.add_argument(
        "--artifact-root", type=Path, help="Relocated content-addressed artifact store; read only"
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New report directory; input evidence is read-only",
    )
    args = parser.parse_args(argv)
    from alphaapollo.workflows.robotics import build_report_from_directory, format_robotics_report

    root, output = args.run_directory.resolve(), args.output.resolve()
    if output == root or root.is_relative_to(output) or output.is_relative_to(root / "episodes"):
        parser.error("output must be a separate report directory, outside input episodes")
    try:
        report = build_report_from_directory(root, artifact_root=args.artifact_root)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Cannot reconstruct report: {type(error).__name__}: {error}\n")
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(
        json.dumps(report, indent=2, allow_nan=False), encoding="utf-8"
    )
    (output / "report.md").write_text(format_robotics_report(report), encoding="utf-8")
    return 0 if report["coverage"]["valid_success"] + report["coverage"]["valid_failure"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
