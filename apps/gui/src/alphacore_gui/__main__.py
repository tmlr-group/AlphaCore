"""Start the optional single-user Alpha workbench on loopback."""

import argparse
import json
import signal
import sys
import threading
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, help="Operator-owned registry JSON file.")
    parser.add_argument("--state", type=Path, help="Private durable task directory.")
    parser.add_argument(
        "--hebe-repository", type=Path, help="Existing Hebe ledger to expose locally."
    )
    parser.add_argument("--hebe-run", help="One Hebe run ID to expose in Improve.")
    parser.add_argument(
        "--port", type=int, default=0, help="Loopback port; default selects a free port."
    )
    args = parser.parse_args(argv)
    if (args.hebe_repository is None) != (args.hebe_run is None):
        parser.error("--hebe-repository and --hebe-run must be supplied together")
    from .http import WorkbenchServer
    from .providers import load_apollo

    try:
        improvement = None
        if args.hebe_repository is not None:
            from .improvement import Improvement

            improvement = Improvement(args.hebe_repository, args.hebe_run)
        provider = load_apollo()
        directory = provider.application_directory()
        service = provider.TaskService(
            args.registry if args.registry is not None else directory / "registry.json",
            args.state if args.state is not None else directory / "tasks",
        )
    except Exception as error:
        print(f"alpha-workbench: {error}", file=sys.stderr)
        return 2

    server = None
    previous = {}
    try:
        server = WorkbenchServer(service, args.port, provider=provider, improvement=improvement)

        def stop(*_):
            threading.Thread(target=server.shutdown, daemon=True).start()

        for signum in (signal.SIGTERM, signal.SIGINT):
            previous[signum] = signal.signal(signum, stop)
        print(
            json.dumps(
                {"url": server.origin, "api_version": 1, "asset_sha256": server.asset_digest}
            ),
            flush=True,
        )
        server.serve_forever(poll_interval=0.1)
        return 0
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        if server:
            server.server_close()
        service.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
