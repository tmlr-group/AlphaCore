"""Run a linked, identity-checked replay without rewriting original evidence."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("execution_id")
    parser.add_argument("evaluation", type=Path, help="Private EvaluationEnvelope YAML/JSON")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--key", required=True)
    parser.add_argument(
        "--target-config", type=Path, help="Private Pi target runtime binding for harness replay"
    )
    parser.add_argument(
        "--trust-source", action="store_true", help="Allow trusted local source; not an OS sandbox"
    )
    args = parser.parse_args(argv)
    from .._hebe_provider import operation

    replay_saved_execution = operation("replay_diana_execution")

    result = replay_saved_execution(
        args.repository,
        args.execution_id,
        args.evaluation,
        output=args.output,
        idempotency_key=args.key,
        target_config=args.target_config,
        trusted_source=args.trust_source,
    )
    print(json.dumps(asdict(result), indent=2))
    return 0 if result.status == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
