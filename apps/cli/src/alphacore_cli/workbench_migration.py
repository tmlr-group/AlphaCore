"""Verified, offline copy of Workbench state; source evidence is retained."""

import argparse
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--destination", type=Path, default=None)
    args = parser.parse_args(argv)
    from alphaapollo.workbench.migrate import application_directory, migrate

    destination = args.destination or application_directory() / "tasks"
    try:
        result = migrate(args.source, destination)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Migration refused: {exc}\n")
    print(
        f"Verified {result['file_count']} files ({result['bytes']} bytes). "
        f"Chat state: {result['destination']}. Source retained as backup."
    )


if __name__ == "__main__":
    main()
