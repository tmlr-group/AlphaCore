# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Run a validated AlphaApollo Workflow with stable command exit codes."""

from __future__ import annotations

import argparse
import asyncio
import signal
import sys
import threading
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import NoReturn


class _Terminated(KeyboardInterrupt):
    """SIGTERM delivered to a running Workflow command."""


def _interrupt_on_sigterm(interrupt_agents=None):
    """Unwind a running Workflow on SIGTERM as on Ctrl-C; return the prior handler.

    External agents run in their own process sessions. Python's default SIGTERM
    action exits without unwinding, so those agents (and their model calls)
    outlived a terminated command. Raising here runs the existing cleanup.
    ``interrupt_agents`` (the provider's hook, when it has one) also stops
    agents running on worker threads, which this main-thread exception cannot
    reach. Later SIGTERMs are ignored so they cannot abort that cleanup.
    Signal handlers can be installed only from the main thread.
    """

    if threading.current_thread() is not threading.main_thread():
        return None

    def terminate(signum, frame):  # noqa: ARG001 - signal handler signature
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if interrupt_agents is not None:
            interrupt_agents()
        raise _Terminated

    return signal.signal(signal.SIGTERM, terminate)


class _ArgumentExit(Exception):
    def __init__(self, status: int, message: str | None = None) -> None:
        self.status = status
        self.message = message
        super().__init__(message)


class _ReturningArgumentParser(argparse.ArgumentParser):
    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        raise _ArgumentExit(status, message)


def main(argv: Sequence[str] | None = None) -> int:
    """Run one configured Workflow and return a stable process exit code."""

    parser = _argument_parser()
    try:
        namespace = parser.parse_args(argv)
    except _ArgumentExit as exc:
        if exc.message:
            stream = sys.stderr if exc.status else sys.stdout
            print(exc.message, end="", file=stream)
        return exc.status

    from alphaapollo.workflows.data import InputDataError
    from alphaapollo.workflows.report import every_run_failed
    from alphaapollo.workflows.run import (
        ConfigError,
        RunRecord,
        load_configured_workflow,
        load_prepared_inputs,
        needs_repeated_run,
        run,
        run_repeated,
        validate_composition_config,
    )

    try:
        config = load_configured_workflow(namespace.config, overrides=namespace.overrides)
    except (ConfigError, InputDataError) as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    import alphaapollo.workflows.run as provider

    # Older providers have no worker-thread hook; the main-thread unwind still runs.
    interrupt_agents = getattr(provider, "interrupt_external_agents", None)
    clear_interrupt = getattr(provider, "clear_external_agent_interrupt", None)
    previous_sigterm = _interrupt_on_sigterm(interrupt_agents)
    try:
        shard = _parse_shard(namespace.shard)
        repeated = needs_repeated_run(config)
        if not repeated:
            if shard is not None or namespace.reverse:
                raise ConfigError("--shard and --reverse require a repeated or scored workflow")
            if namespace.workdir is not None:
                config = replace(
                    config, output=replace(config.output, directory=Path(namespace.workdir))
                )
            if namespace.no_resume:
                config = replace(config, execution=replace(config.execution, resume=False))
        validate_composition_config(config)
        if repeated:
            total_inputs = len(load_prepared_inputs(config))
            if config.execution.limit is not None:
                total_inputs = min(config.execution.limit, total_inputs)
            total = total_inputs * config.execution.samples
            completed = 0
            progress_lock = threading.Lock()

            def progress(record: RunRecord) -> None:
                nonlocal completed
                with progress_lock:
                    completed += 1
                    current = completed
                if not namespace.quiet:
                    tag = "resume" if record.resumed else "run"
                    mark = {True: "ok", False: "x", None: "?"}[record.correct]
                    print(
                        f"[{current}/{total}] {tag} {record.problem_id} "
                        f"seed={record.seed} correct={mark}",
                        file=sys.stderr,
                    )

            report = run_repeated(
                config,
                workdir=namespace.workdir,
                resume=config.execution.resume and not namespace.no_resume,
                progress=progress,
                shard=shard,
                reverse=namespace.reverse,
            )
        else:
            report = None
            run(config)
    except (ConfigError, InputDataError) as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    except _Terminated:
        print("workflow terminated", file=sys.stderr)
        return 128 + signal.SIGTERM
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("workflow cancelled", file=sys.stderr)
        return 130
    except BaseException as exc:  # noqa: BLE001 - command boundary reports without traceback
        print(f"workflow failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
        if clear_interrupt is not None:
            clear_interrupt()

    # A run in which nothing ran is not a run that scored zero. Every cell ending
    # in a typed error is how an unreachable server or an unserved model name
    # arrives here, and exiting 0 beside a report of 0.000 hands that back as a
    # measurement. The report is still written: it holds the evidence.
    if report is not None and every_run_failed(report):
        message = (
            "workflow failed: all runs ended in a typed error and none produced an "
            "answer, so the report's rates measure nothing; see the per-cell "
            "result.json error field"
        )
        print(message, file=sys.stderr)
        return 1
    return 0


def _argument_parser() -> _ReturningArgumentParser:
    parser = _ReturningArgumentParser(
        prog="python -m alphaapollo.workflows.main",
        description="Run a validated AlphaApollo Reasoning Workflow.",
        allow_abbrev=False,
    )
    parser.add_argument("--config", required=True, help="JSON or YAML RunConfig path")
    parser.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="A.B=VALUE",
        help="override one mapping value; may be repeated",
    )
    parser.add_argument("--workdir", default=None, help="override output directory for this run")
    parser.add_argument("--no-resume", action="store_true", help="ignore cached workflow state")
    parser.add_argument("--quiet", action="store_true", help="suppress per-cell progress")
    parser.add_argument(
        "--shard",
        default=None,
        metavar="I/N",
        help="run cell shard I of N (repeated or scored workflows)",
    )
    parser.add_argument(
        "--reverse",
        action="store_true",
        help="process cells tail-first (repeated or scored workflows)",
    )
    return parser


def _parse_shard(value: str | None) -> tuple[int, int] | None:
    from alphaapollo.workflows.config import ConfigError

    if value is None:
        return None
    try:
        index_text, count_text = value.split("/", 1)
        shard = (int(index_text), int(count_text))
    except ValueError as exc:
        raise ConfigError(f"--shard expects I/N, got {value!r}") from exc
    index, count = shard
    if count < 1 or not 0 <= index < count:
        raise ConfigError(f"invalid shard {value!r}: need 0 <= I < N")
    return shard


if __name__ == "__main__":
    raise SystemExit(main())
