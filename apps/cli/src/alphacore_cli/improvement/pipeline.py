"""Run a complete declared pipeline: python -m alphahebe.pipeline recipe.yaml."""

from __future__ import annotations

import argparse
import json


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe")
    parser.add_argument(
        "--validate", action="store_true", help="Compile configuration without effects"
    )
    args = parser.parse_args(argv)
    from .._hebe_provider import operation

    load_pipeline_config = operation("load_pipeline_config")
    run_pipeline = operation("run_pipeline")

    config = load_pipeline_config(args.recipe)
    result = config.identity if args.validate else run_pipeline(config)
    print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
