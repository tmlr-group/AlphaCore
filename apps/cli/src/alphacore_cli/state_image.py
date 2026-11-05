"""Verify the declared STATE image identity through Apollo's public operation."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from ._serving import provider

MODULE = "alphaapollo.domains.bio.tools.state_image_identity"
LEGACY_MODULE = "alphaapollo.common.execution.tools.bio.state_image_identity"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--mapping", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, default=Path("/models/state-model"))
    args = parser.parse_args(argv)
    identity = provider(parser, MODULE, legacy=LEGACY_MODULE).verify_state_image_identity(
        identity_path=args.identity, mapping_path=args.mapping, model_dir=args.model_dir
    )
    print(json.dumps({"model_spec_digest": identity["model_spec_digest"], "status": "verified"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
