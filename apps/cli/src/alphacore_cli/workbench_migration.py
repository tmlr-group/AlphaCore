"""Verified, offline copy of Workbench state; source evidence is retained."""

import argparse
from importlib import import_module
from pathlib import Path


def _load_migration():
    module = "alphaapollo.task_service.migrate"
    try:
        return import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module and not module.startswith(str(error.name) + "."):
            raise
        return import_module("alphaapollo.workbench.migrate")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--destination", type=Path, default=None)
    args = parser.parse_args(argv)
    provider = _load_migration()

    destination = args.destination or provider.application_directory() / "tasks"
    try:
        result = provider.migrate(args.source, destination)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Migration refused: {exc}\n")
    print(
        f"Verified {result['file_count']} files ({result['bytes']} bytes). "
        f"Chat state: {result['destination']}. Source retained as backup."
    )


if __name__ == "__main__":
    main()
