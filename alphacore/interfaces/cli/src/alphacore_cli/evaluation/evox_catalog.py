"""Prepare a content-bound EvoX native catalog with the Diana provider."""

import argparse
from pathlib import Path

from ._provider import parsed_provider


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repository",
        required=True,
        type=Path,
        help="Existing clean SkyDiscover Git checkout",
    )
    parser.add_argument(
        "--revision", required=True, help="Exact lowercase 40-character checkout commit"
    )
    parser.add_argument("--task", required=True, metavar="TASK")
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New catalog JSON outside that checkout",
    )
    args = parser.parse_args(argv)
    provider = parsed_provider(
        parser, "alphadiana.benchmarks.command_api", "BENCHMARK_COMMAND_API_VERSION"
    )
    if args.task not in provider.supported_evox_catalog_tasks():
        parser.error(f"unsupported task: {args.task!r}")
    try:
        provider.prepare_evox_catalog(args.repository, args.revision, args.task, args.output)
    except ModuleNotFoundError as exc:
        parser.exit(
            1,
            f"Preparation dependency missing ({exc.name}). Install the pinned AlphaDiana "
            "checkout with [evox-native] extras; see the EvoX package README.\n",
        )
    except (OSError, ValueError, SyntaxError) as exc:
        parser.exit(1, f"Catalog preparation failed: {exc}\n")
    print(f"Prepared {args.task}: {args.output.expanduser().absolute()}")


if __name__ == "__main__":
    main()
