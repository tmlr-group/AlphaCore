# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Run Robotics or reconstruct a report through the public Apollo operation."""

from __future__ import annotations

import signal
import threading
from collections.abc import Sequence


class _Terminated(KeyboardInterrupt):
    """SIGTERM delivered to a running Robotics command."""


def _interrupt_on_sigterm():
    """Unwind a running Robotics evaluation on SIGTERM as on Ctrl-C; return the prior handler.

    Python's default SIGTERM action exits without unwinding, so an episode's
    workspace container, robot socket directory, Pi session and simulator worker
    outlived a terminated command. Raising here runs their existing cleanup.
    Signal handlers can be installed only from the main thread.
    """

    if threading.current_thread() is not threading.main_thread():
        return None

    def terminate(signum, frame):  # noqa: ARG001 - signal handler signature
        raise _Terminated

    return signal.signal(signal.SIGTERM, terminate)


def main(argv: Sequence[str] | None = None) -> int:
    """Run Robotics or reconstruct its report without entering the general runner."""
    import argparse
    import asyncio
    import sys

    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["report"]:
        from alphacore_cli.robotics_report import main as report_main

        return report_main(arguments[1:])
    parser = argparse.ArgumentParser(
        prog="python -m alphaapollo.workflows.robotics", allow_abbrev=False
    )
    parser.add_argument("--config", required=True)
    parser.add_argument("--workdir")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--set", dest="overrides", action="append", default=[], metavar="A.B=VALUE")
    try:
        args = parser.parse_args(arguments)
    except SystemExit as exc:
        return int(exc.code)
    from alphaapollo.workflows.config import ConfigError
    from alphaapollo.workflows.data import InputDataError
    from alphaapollo.workflows.robotics import (
        load_configured_robotics,
        robotics_report_failed,
        run_robotics_evaluation,
    )

    previous_sigterm = _interrupt_on_sigterm()
    try:
        config = load_configured_robotics(args.config, overrides=args.overrides)
        report = run_robotics_evaluation(
            config, workdir=args.workdir, resume=config.execution.resume and not args.no_resume
        )
    except (ConfigError, InputDataError) as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    except _Terminated:
        print("robotics terminated", file=sys.stderr)
        return 128 + signal.SIGTERM
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("robotics cancelled", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"robotics failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
    if report.get("type") == "robotics_ensemble" and report.get("status") in {
        "NO_SELECTION",
        "PARTIAL_SELECTION",
    }:
        print(
            f"{len(report['abstentions'])} scheduled Episode(s) have no eligible candidates; "
            "valid replica results are preserved; see abstentions in the ensemble report",
            file=sys.stderr,
        )
        return 1
    if robotics_report_failed(report):
        print(
            "robotics run has no complete validated measurement; inspect its report and evidence",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
