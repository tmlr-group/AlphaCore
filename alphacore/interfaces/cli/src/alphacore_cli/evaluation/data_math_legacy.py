"""Explain migration of the former Math workflow recipe command."""

import sys

from .data import preparation_provider


def main(argv=None):
    _, provider = preparation_provider("math.prepare")
    print(provider.migration_message(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
