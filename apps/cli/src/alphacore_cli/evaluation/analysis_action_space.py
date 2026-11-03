"""Offline analysis presentation over the public Diana analysis provider."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ._provider import parsed_provider


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--max-clusters", type=int, default=4)
    parser.add_argument("--stdout", action="store_true")
    return parser


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)
    provider = parsed_provider(
        parser, "alphadiana.analysis.command_api", "ANALYSIS_COMMAND_API_VERSION"
    )
    output_paths = provider.action_space(
        results_dir=args.results_dir, run_id=args.run_id, max_clusters=args.max_clusters
    )
    if args.stdout:
        markdown = output_paths["report_md"].read_text(encoding="utf-8")
        sys.stdout.write(markdown)
        if not markdown.endswith("\n"):
            sys.stdout.write("\n")
    for path in output_paths.values():
        sys.stdout.write(f"Wrote {path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
