"""Run both frozen judge arms on an evaluator-owned calibration manifest."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ._provider import parsed_provider


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--requests", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    provider = parsed_provider(
        parser, "alphadiana.measurement.commands", "MEASUREMENT_COMMAND_API_VERSION"
    )
    summary = provider.calibrate_from_files(
        manifest=args.manifest,
        requests=args.requests,
        config=args.config,
        output=args.output,
        api_key=os.environ.get(args.api_key_env, ""),
        repeats=args.repeats,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if all(arm["valid"] for arm in summary["arms"].values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
