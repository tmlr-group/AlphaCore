"""Inspect, export and restore durable improvement history."""

import argparse
import json
import os
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    subparsers = parser.add_subparsers(dest="command", required=True)
    inspect_parser = subparsers.add_parser("inspect")
    inspect_parser.add_argument("run_id")
    export_parser = subparsers.add_parser("export")
    export_parser.add_argument("version_id")
    export_parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--protected-token-env",
        help="Explicit environment variable for protected measurement access; never a token value",
    )
    history_parser = subparsers.add_parser(
        "history", help="Joined candidate/version/performance view"
    )
    history_parser.add_argument("run_id")
    history_parser.add_argument("--content", action="store_true")
    versions_parser = subparsers.add_parser("versions")
    versions_parser.add_argument("run_id")
    version_parser = subparsers.add_parser("version")
    version_parser.add_argument("version_id")
    diff_parser = subparsers.add_parser("diff")
    diff_parser.add_argument("before_version_id")
    diff_parser.add_argument("after_version_id")
    for name in ("measurements", "performance"):
        command = subparsers.add_parser(name)
        command.add_argument("run_id")
        command.add_argument("--scope", required=name == "performance")
        if name == "performance":
            command.add_argument(
                "--direction", choices=("maximize", "minimize"), default="maximize"
            )
    materialize_parser = subparsers.add_parser("materialize")
    materialize_parser.add_argument("version_id")
    materialize_parser.add_argument("destination", type=Path)
    restore_parser = subparsers.add_parser("restore")
    restore_parser.add_argument("run_id")
    restore_parser.add_argument("version_id")
    restore_parser.add_argument("destination", type=Path)
    restore_parser.add_argument("--expected-version", required=True)
    restore_parser.add_argument("--reason", required=True)
    restore_parser.add_argument("--key", required=True)
    select_parser = subparsers.add_parser("select", help="Record artifact choice, not deployment")
    select_parser.add_argument("run_id")
    select_parser.add_argument("version_id")
    select_parser.add_argument("--expected-version", required=True)
    select_parser.add_argument("--reason", required=True)
    select_parser.add_argument("--key", required=True)
    fork_parser = subparsers.add_parser("fork", help="Create a new baseline from exact old content")
    fork_parser.add_argument("version_id")
    fork_parser.add_argument("new_run_id")
    fork_parser.add_argument("--reason", required=True)
    fork_parser.add_argument("--key", required=True)
    fork_parser.add_argument("--manifest", type=Path)
    args = parser.parse_args(argv)
    with ExitStack() as resources:
        return _run(args, parser, resources)


def _run(args: argparse.Namespace, parser: argparse.ArgumentParser, resources: ExitStack) -> int:
    access_token = None
    if args.protected_token_env:
        access_token = os.environ.get(args.protected_token_env)
        if not access_token:
            parser.error("The explicitly named protected-token environment variable is unset")
    from .._hebe_provider import operation

    RunRepository = operation("RunRepository")
    export_artifact = operation("export_artifact")
    inspect_run = operation("inspect_run")

    if access_token is not None and args.command in {"history", "measurements", "performance"}:
        open_existing = getattr(RunRepository, "open_existing_protected", None)
        if not callable(open_existing):
            parser.error(
                "Protected measurement access requires a Hebe provider "
                "with read-only history support"
            )
        try:
            repository = resources.enter_context(
                open_existing(args.repository, access_token=access_token)
            )
        except PermissionError:
            parser.error("Protected evidence access denied")
        except (RuntimeError, ValueError):
            parser.error("Protected measurement access requires an existing run repository")
    else:
        repository = RunRepository(args.repository)
    RunHistory = operation("RunHistory")
    fork_version = operation("fork_version")
    materialize_version = operation("materialize_version")
    restore_version = operation("restore_version")

    history = RunHistory(repository)
    if args.command == "inspect":
        result = inspect_run(repository, args.run_id)
    elif args.command == "export":
        print(export_artifact(repository, args.version_id, args.destination))
        return 0
    elif args.command == "history":
        result = history.inspect(
            args.run_id, include_content=args.content, access_token=access_token
        )
    elif args.command == "versions":
        result = history.inspect(args.run_id)["versions"]
    elif args.command == "version":
        result = history.version(args.version_id)
    elif args.command == "diff":
        result = history.diff(args.before_version_id, args.after_version_id)
    elif args.command in {"measurements", "performance"}:
        result = getattr(history, args.command)(
            args.run_id,
            scope=args.scope,
            access_token=access_token,
            **({"direction": args.direction} if args.command == "performance" else {}),
        )
    elif args.command == "materialize":
        print(materialize_version(repository, args.version_id, args.destination))
        return 0
    elif args.command == "restore":
        result = restore_version(
            repository,
            run_id=args.run_id,
            version_id=args.version_id,
            destination=args.destination,
            expected_previous_version_id=args.expected_version,
            reason=args.reason,
            idempotency_key=args.key,
        )
    elif args.command == "select":
        result = repository.record_selection(
            run_id=args.run_id,
            selected_version_id=args.version_id,
            expected_previous_version_id=args.expected_version,
            reason=args.reason,
            idempotency_key=args.key,
            metadata={"kind": "manual-artifact-choice"},
        )
    else:
        manifest = json.loads(args.manifest.read_text()) if args.manifest else None
        result = asdict(
            fork_version(
                repository,
                args.version_id,
                new_run_id=args.new_run_id,
                manifest=manifest,
                reason=args.reason,
                idempotency_key=args.key,
            )
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
