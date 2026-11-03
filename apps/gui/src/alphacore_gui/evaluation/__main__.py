"""Serve the evaluation dashboard using the installed Diana service."""

import argparse
import os
import sys
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument("--configs-dir", type=Path)
    parser.add_argument("--dotenv", type=Path)
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("ALPHADIANA_BACKEND_PORT", "8000"))
    )
    args = parser.parse_args(argv)
    try:
        import uvicorn

        from .app import create_app

        app = create_app(
            results_dir=args.results_dir, configs_dir=args.configs_dir, dotenv_path=args.dotenv
        )
    except (ImportError, RuntimeError) as error:
        print(f"alpha-evaluation-dashboard: {error}", file=sys.stderr)
        return 2
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
