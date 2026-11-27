"""Replay a protected model evaluation from its saved specification."""

import argparse
import json
import signal
from dataclasses import asdict
from pathlib import Path


def main(argv=None):
    def cancel(signum, frame):
        raise KeyboardInterrupt("model evaluation replay cancellation requested")

    signal.signal(signal.SIGTERM, cancel)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument(
        "evaluation_spec", type=Path, help="Private envelope plus fixed sampling settings"
    )
    parser.add_argument("output", type=Path)
    parser.add_argument("execution_id")
    parser.add_argument("idempotency_key")
    args = parser.parse_args(argv)
    from .._hebe_provider import operation

    EvaluationEnvelope = operation("DianaEvaluationEnvelope")
    DianaModelEvaluator = operation("DianaModelEvaluator")
    RunRepository = operation("RunRepository")

    spec = json.loads(args.evaluation_spec.read_text())
    envelope = EvaluationEnvelope(**spec.pop("envelope"))
    evaluator = DianaModelEvaluator(RunRepository(args.repository), args.output, envelope, **spec)
    print(
        json.dumps(
            asdict(evaluator.replay(args.execution_id, idempotency_key=args.idempotency_key)),
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
