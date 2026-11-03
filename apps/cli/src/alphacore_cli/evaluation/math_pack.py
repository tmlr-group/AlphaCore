"""Export the Diana math optimization task pack."""

import argparse
from pathlib import Path

from ._provider import parsed_provider


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    provider = parsed_provider(
        parser, "alphadiana.benchmarks.command_api", "BENCHMARK_COMMAND_API_VERSION"
    )
    provider.materialize_math_pack(args.output)


if __name__ == "__main__":
    main()
