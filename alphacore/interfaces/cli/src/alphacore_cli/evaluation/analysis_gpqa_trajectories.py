"""Offline analysis presentation over the public Diana analysis provider."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ._provider import parsed_provider


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument(
        "--measurement-summary",
        type=Path,
        default=None,
        help="Optional analyze_tools measurement_summary.json to fold into trajectory metrics.",
    )
    parser.add_argument("--stdout", action="store_true")
    return parser


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)
    provider = parsed_provider(
        parser, "alphadiana.analysis.command_api", "ANALYSIS_COMMAND_API_VERSION"
    )
    output_paths = provider.gpqa_trajectories(
        results_dir=args.results_dir,
        output_dir=args.output_dir,
        measurement_summary=args.measurement_summary,
    )
    if args.stdout:
        sys.stdout.write((output_paths["latex_appendix"]).read_text(encoding="utf-8"))
        sys.stdout.write("\n\n")
        sys.stdout.write((output_paths["discussion"]).read_text(encoding="utf-8"))
        sys.stdout.write("\n")

    for path in output_paths.values():
        sys.stdout.write(f"Wrote {path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
