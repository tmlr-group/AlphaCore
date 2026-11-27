"""Canonical JSON bytes for stable configuration and artifact comparisons."""

import copy
import json


def canonical_json_bytes(value: object) -> bytes:
    """Preserve the historical JSON encoding and reject non-finite values."""
    return json.dumps(
        copy.deepcopy(value), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
