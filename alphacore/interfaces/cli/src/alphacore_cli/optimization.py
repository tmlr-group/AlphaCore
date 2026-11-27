"""Compatibility entry point for the Workflow optimization command."""

from .workflow_optimization import main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
