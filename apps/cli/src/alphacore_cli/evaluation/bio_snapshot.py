"""Build a public Bio evidence snapshot with the Diana provider."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from ._provider import parsed_provider


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", action="append", required=True, dest="candidates")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--records-per-candidate", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args(argv)
    provider = parsed_provider(
        parser, "alphadiana.data_preprocess.bio.command_api", "BIO_COMMAND_API_VERSION"
    )

    try:
        provenance = provider.build_snapshot_files(
            args.candidates,
            args.out,
            records_per_candidate=args.records_per_candidate,
            timeout=args.timeout,
        )
    except provider.EmptyCaptureUnsupported as exc:
        print(json.dumps({"status": "unsupported", "error": {"code": exc.code}}), file=sys.stderr)
        return 2
    print(json.dumps(provenance, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover - operator entry point
    raise SystemExit(main())
