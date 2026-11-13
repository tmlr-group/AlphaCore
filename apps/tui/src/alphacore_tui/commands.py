"""Script the same local operations that the terminal and browser use."""

import argparse
import json
import sys
from pathlib import Path

from .workbench import Dashboard


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Explicit loopback service URL.")
    commands = parser.add_subparsers(dest="operation", required=True)
    events = commands.add_parser("events")
    events.add_argument("task_id")
    events.add_argument("--after", type=int, default=0)
    decide = commands.add_parser("decide")
    decide.add_argument("task_id")
    decide.add_argument("operation_id")
    decide.add_argument("decision", choices=("allow", "deny"))
    commands.add_parser("jobs")
    for name in ("job", "logs", "cancel", "resume"):
        commands.add_parser(name).add_argument("job_id")
    commands.add_parser("evaluate").add_argument("request", type=Path)
    commands.add_parser("history")
    choose = commands.add_parser("select")
    choose.add_argument("version_id")
    choose.add_argument("--expected-version", required=True)
    choose.add_argument("--reason", required=True)
    choose.add_argument("--key", required=True)
    args = parser.parse_args(argv)
    name = args.operation
    try:
        client = Dashboard(args.url, apollo=name in {"events", "decide", "history", "select"})
        if name == "events":
            result = client.events(args.task_id, args.after)
        elif name == "decide":
            result = client.decide(args.task_id, args.operation_id, args.decision)
        elif name == "evaluate":
            body = json.loads(args.request.read_text(encoding="utf-8"))
            if not isinstance(body, dict):
                raise ValueError("The Diana job request must be a JSON object.")
            result = client.create_job(body)
        elif name in {"cancel", "resume"}:
            result = client.change_job(args.job_id, name)
        elif name == "logs":
            result = {"job_id": args.job_id, "logs": client.job_logs(args.job_id)}
        elif name == "job":
            result = client.job(args.job_id)
        elif name == "jobs":
            result = client.jobs()
        elif name == "history":
            result = client.improvement()
        else:
            result = client.select_version(
                {
                    "version_id": args.version_id,
                    "expected_version_id": args.expected_version,
                    "reason": args.reason,
                    "idempotency_key": args.key,
                }
            )
        if name in {"job", "evaluate", "resume"}:
            result = {key: value for key, value in result.items() if key != "original_request"}
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        print(f"alpha-workbench-op: {error}", file=sys.stderr)
        return 1
