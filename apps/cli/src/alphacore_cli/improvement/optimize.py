"""Run a declared optimization with durable protected evaluation."""

import argparse
import json
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    from .._hebe_provider import operation

    run_file = operation("optimize_diana_file")

    print(json.dumps(run_file(args.config, args.output, resume=args.resume), indent=2))


if __name__ == "__main__":
    main()
