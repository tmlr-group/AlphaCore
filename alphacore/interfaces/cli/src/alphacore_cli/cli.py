"""Command presentation over public backend APIs, with lazy provider loading."""

import argparse
import importlib
import json
import signal
import sys
from pathlib import Path


class ProviderUnavailable(RuntimeError):
    """The selected operation has no compatible installed backend."""


def _apollo_execution():
    try:
        provider = importlib.import_module("alphaapollo.execution")
    except ModuleNotFoundError as error:
        if error.name in {"alphaapollo", "alphaapollo.execution"}:
            raise ProviderUnavailable(
                "Run requires a compatible AlphaApollo installation. "
                "Install the Apollo wheel from your validated system combination."
            ) from error
        raise ProviderUnavailable(
            f"The Apollo installation is missing its dependency {error.name!r}."
        ) from error
    if getattr(provider, "EXECUTION_API_VERSION", None) != 1:
        raise ProviderUnavailable("Run requires Apollo execution API version 1.")
    for name in ("RunControl", "load_run_config", "execute_problem"):
        if not callable(getattr(provider, name, None)):
            raise ProviderUnavailable(f"The Apollo execution API is missing {name}.")
    return provider


def _parser():
    parser = argparse.ArgumentParser(prog="alpha", description="Run Alpha system operations.")
    operations = parser.add_subparsers(dest="operation", required=True)
    run = operations.add_parser("run", help="Run one public problem with an Apollo workflow.")
    run.add_argument("--config", type=Path, required=True, help="Workflow YAML configuration.")
    run.add_argument("--task-id", required=True, help="Identity recorded for this problem.")
    run.add_argument("--problem", required=True, help="Public problem text.")
    run.add_argument("--output-dir", type=Path, required=True, help="New or empty run directory.")
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        provider = _apollo_execution()
        config = provider.load_run_config(args.config)
        control = provider.RunControl()
    except Exception as error:
        print(f"alpha: {error}", file=sys.stderr)
        return 2

    def interrupt(signum, frame):
        control.cancel()
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGINT, interrupt)
    try:
        result = provider.execute_problem(
            config,
            task_id=args.task_id,
            problem=args.problem,
            output_dir=args.output_dir,
            control=control,
        )
        if result.status not in {"completed", "incomplete"}:
            raise ValueError(f"Unsupported Apollo execution status: {result.status!r}")
        summary = {
            name: getattr(result, name)
            for name in (
                "task_id",
                "final_answer",
                "status",
                "termination_reason",
                "wall_seconds",
                "model_calls",
                "tool_calls",
                "prompt_tokens",
                "completion_tokens",
            )
        }
        summary["trajectory_path"] = str(result.trajectory_path)
        print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
        return 0 if result.status == "completed" else 1
    except KeyboardInterrupt:
        control.cancel()
        print("alpha: Run interrupted; cancellation requested.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"alpha: Execution failed: {error}", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGINT, previous)
