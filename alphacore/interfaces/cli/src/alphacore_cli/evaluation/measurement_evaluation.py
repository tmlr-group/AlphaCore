"""Compatibility entry point for the measurement report command."""

from .measurement_report import main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
