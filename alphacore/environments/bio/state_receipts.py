"""STATE inference receipts with caller-selected expected model and seed."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from alphacore.storage.hashing import file_sha256 as _sha256

from .state_model import validate_sha256_digest

_RECEIPT_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class StateInferenceReceipt:
    """Verifiable identity of one published STATE response matrix."""

    schema_version: int
    image_reference: str
    image_digest: str
    checkpoint_sha256: str
    basal_sha256: str
    candidate_tsv_sha256: str
    output_sha256: str
    control_perturbation: str
    pert_col: str
    celltype_col: str
    batch_col: str
    seed: int


def _require_regular_file(path: Path, *, name: str) -> None:
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(f"STATE {name} is missing or a symlink: {path}")


def _require_non_negative_seed(seed: int) -> None:
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("STATE inference seed must be a non-negative integer")


def state_inference_receipt_path(output: Path) -> Path:
    output = Path(output)
    return output.with_name(f"{output.name}.receipt.json")


def load_state_inference_receipt(
    output: Path,
    *,
    expected_seed: int,
    expected_checkpoint_sha256: str,
) -> StateInferenceReceipt:
    """Load a receipt and verify that it still names the published output bytes."""

    output = Path(output)
    _require_regular_file(output, name="output")
    _require_non_negative_seed(expected_seed)
    validate_sha256_digest(expected_checkpoint_sha256, field_name="expected_checkpoint_sha256")
    receipt_path = state_inference_receipt_path(output)
    _require_regular_file(receipt_path, name="receipt")
    payload = json.loads(receipt_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("STATE inference receipt must be a JSON object")
    try:
        receipt = StateInferenceReceipt(**payload)
    except TypeError as exc:
        raise ValueError("STATE inference receipt has an invalid schema") from exc
    text_fields = (
        receipt.image_reference,
        receipt.image_digest,
        receipt.checkpoint_sha256,
        receipt.basal_sha256,
        receipt.candidate_tsv_sha256,
        receipt.output_sha256,
        receipt.control_perturbation,
        receipt.pert_col,
        receipt.celltype_col,
        receipt.batch_col,
    )
    if any(not isinstance(value, str) or not value for value in text_fields):
        raise ValueError("STATE inference receipt has a non-string or empty field")
    if not receipt.image_digest.startswith("sha256:"):
        raise ValueError("STATE inference receipt image_digest must use sha256")
    for name, digest in (
        ("image_digest", receipt.image_digest.removeprefix("sha256:")),
        ("checkpoint_sha256", receipt.checkpoint_sha256),
        ("basal_sha256", receipt.basal_sha256),
        ("candidate_tsv_sha256", receipt.candidate_tsv_sha256),
        ("output_sha256", receipt.output_sha256),
    ):
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            raise ValueError(f"STATE inference receipt has an invalid {name}")
    if (
        isinstance(receipt.schema_version, bool)
        or not isinstance(receipt.schema_version, int)
        or receipt.schema_version != _RECEIPT_SCHEMA_VERSION
    ):
        raise ValueError("STATE inference receipt version is unsupported")
    _require_non_negative_seed(receipt.seed)
    if receipt.seed != expected_seed:
        raise ValueError("STATE inference receipt seed does not match the selected binding")
    if receipt.checkpoint_sha256 != expected_checkpoint_sha256:
        raise ValueError("STATE inference receipt checkpoint does not match the selected binding")
    if _sha256(output) != receipt.output_sha256:
        raise ValueError("STATE output digest does not match its inference receipt")
    return receipt
