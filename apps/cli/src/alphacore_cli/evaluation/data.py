"""Select a public Diana dataset preparation command."""

from __future__ import annotations

import argparse
import importlib

from ._provider import parsed_provider

_COMMANDS = {
    "math": "data_math_legacy",
    "prepare-aime": "data_prepare_aime",
    "prepare-custom-data": "data_prepare_custom_data",
    "prepare-deep-research": "data_prepare_deep_research",
    "prepare-deep-research-datasets": "data_prepare_deep_research_datasets",
    "prepare-deep-search": "data_prepare_deep_search",
    "robotics-generate-libero-catalog": "data_robotics_generate_libero_catalog",
    "robotics-generate-robocasa-snapshot": "data_robotics_generate_robocasa_snapshot",
    "robotics-prepare-calvin": "data_robotics_prepare_calvin",
    "robotics-prepare-libero": "data_robotics_prepare_libero",
    "robotics-prepare-liberopro": "data_robotics_prepare_liberopro",
    "robotics-prepare-robocasa": "data_robotics_prepare_robocasa",
    "robotics-prepare-robodojo": "data_robotics_prepare_robodojo",
    "robotics-prepare-vlabench": "data_robotics_prepare_vlabench",
}


def preparation_provider(name):
    parser = argparse.ArgumentParser(add_help=False)
    api = parsed_provider(
        parser, "alphadiana.data_preprocess.command_api", "PREPARATION_API_VERSION"
    )
    return api, api.get_builder(name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builder", choices=tuple(_COMMANDS))
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    module = importlib.import_module(f"alphacore_cli.evaluation.{_COMMANDS[args.builder]}")
    return module.main(args.arguments)


if __name__ == "__main__":
    raise SystemExit(main())
