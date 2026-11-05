"""Serve Apollo-Bio tools over MCP stdio."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from ._serving import provider

MODULE = "alphaapollo.domains.bio.tools.mcp"
LEGACY_MODULE = "alphaapollo.common.execution.tools.bio.mcp"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--factory", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--tools", help="Comma-separated tool IDs; defaults are selected by Apollo")
    parser.add_argument("--session-id", default=None)
    parser.add_argument("--timeout-s", type=float, default=None)
    parser.add_argument("--max-tool-calls", type=int, default=None)
    args = parser.parse_args(argv)
    values = vars(args)
    tools = values.pop("tools")
    values["tool_ids"] = (
        None if tools is None else tuple(part.strip() for part in tools.split(",") if part.strip())
    )
    provider(parser, MODULE, legacy=LEGACY_MODULE).serve_bio_mcp(**values)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
