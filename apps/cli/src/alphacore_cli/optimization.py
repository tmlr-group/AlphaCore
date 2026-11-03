"""Compose AlphaHebe prompt optimization with the AlphaApollo Workflow runtime."""

import argparse
import json
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="AlphaHebe composition YAML")
    parser.add_argument(
        "--output-directory",
        type=Path,
        help="override the configured experiment output directory",
    )
    args = parser.parse_args(argv)

    from alphaapollo.applications.optimization.main import (
        OptimizationEnvironmentError,
        run_configured_optimization,
    )

    try:
        result = run_configured_optimization(args.config, output_directory=args.output_directory)
    except OptimizationEnvironmentError as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
