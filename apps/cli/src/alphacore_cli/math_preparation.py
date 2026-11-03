"""Prepare public Math data and a native Workflow run recipe."""

import argparse
import json
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--task-ids", nargs="+", type=int)
    selection.add_argument("--official-task-ids", nargs="+")
    selection.add_argument("--all-tasks", action="store_true")
    parser.add_argument("--list-tasks", action="store_true")
    parser.add_argument("--rounds", type=int, help="Total proposals in an iterative recipe")
    args = parser.parse_args(argv)
    if not args.list_tasks and args.output is None:
        parser.error("--output is required when preparing data")
    from alphaapollo.workflows.prepare_math import prepare

    try:
        result = prepare(
            args.config,
            args.output,
            indices=args.task_ids,
            official_ids=args.official_task_ids,
            all_tasks=args.all_tasks,
            list_tasks=args.list_tasks,
            rounds=args.rounds,
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f"Math data preparation failed: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
