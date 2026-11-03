'Prepare local DeepResearch Bench data.'
from __future__ import annotations

import argparse
from pathlib import Path
from collections.abc import Sequence

from .data import preparation_provider

def main(argv=None) -> None:
    api, provider = preparation_provider('prepare_deep_research')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--benchmark", choices=("deepresearch-bench",), default="deepresearch-bench"
    )
    parser.add_argument("--input-path", type=Path, required=True)
    parser.add_argument("--reference-path", type=Path, required=True)
    parser.add_argument("--dataset-version", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--output-format", choices=("parquet", "jsonl", "json"), default="parquet")
    parser.add_argument("--if-exists", choices=("reuse", "refresh", "error"), default="reuse")
    result = provider.prepare(**vars(parser.parse_args(argv)))
    print(result.manifest_path)


if __name__ == "__main__":
    raise SystemExit(main())
