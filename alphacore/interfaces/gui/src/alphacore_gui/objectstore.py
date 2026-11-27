"""Compatibility entry point for the immutable object store receiver."""

from .object_store_receiver import LIMIT, create_app, main

__all__ = ["LIMIT", "create_app", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
