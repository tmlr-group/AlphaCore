"""Native workspace HTTP and official MCP clients with server-owned admission."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--workspace", default="local")
    parser.add_argument("--credential-env", default="DIANA_WORKSPACE_TOKEN")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities")
    call = commands.add_parser("call")
    call.add_argument("operation")
    call.add_argument("--input", type=Path, help="JSON arguments file; omitted reads stdin")
    gate = commands.add_parser("gate", help="Canonical machine gate; exits 0 only for pass")
    gate.add_argument("--input", type=Path, required=True)
    mcp = commands.add_parser("mcp", help="Serve official MCP stdio; default tools are read-only")
    mcp.add_argument("--operations", help="Explicit comma-separated capability allowlist")
    args = parser.parse_args(argv)
    try:
        from alphacore.workspace_client.http_client import WorkspaceClient

        client = WorkspaceClient(
            args.url, workspace_id=args.workspace, token=os.environ.get(args.credential_env)
        )
        if args.command == "mcp":
            from alphacore.workspace_client.mcp_server import serve

            asyncio.run(
                serve(
                    client,
                    operations=args.operations.split(",") if args.operations else None,
                    server_name="diana-native-workspace",
                )
            )
            return 0
        if args.command == "capabilities":
            result = client.capabilities()
        else:
            raw = args.input.read_text() if args.input else sys.stdin.read(8 * 1024 * 1024 + 1)
            if len(raw.encode()) > 8 * 1024 * 1024:
                raise ValueError("workspace input exceeds 8 MiB")
            result = client.execute(
                "gate.evaluate" if args.command == "gate" else args.operation, json.loads(raw)
            )
        print(json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False))
        if args.command == "gate":
            code = result.get("exit_code", 0 if result["state"] == "pass" else 3)
            if (
                type(code) is not int
                or code not in {0, 1, 2, 3}
                or (code == 0) != (result["state"] == "pass")
            ):
                raise ValueError("workspace returned an invalid machine gate outcome")
            return code
        return 0
    except (ImportError, ValueError, RuntimeError, OSError) as error:
        print(f"alpha-workspace: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
