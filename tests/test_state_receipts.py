import hashlib
import json

import pytest

from alphacore.environments.bio.state_receipts import (
    load_state_inference_receipt,
    state_inference_receipt_path,
)


@pytest.fixture
def receipt(tmp_path):
    output = tmp_path / "matrix.h5ad"
    output.write_bytes(b"Frozen output fixture")
    payload = {
        "schema_version": 1,
        "image_reference": "state@sha256:" + "a" * 64,
        "image_digest": "sha256:" + "a" * 64,
        "checkpoint_sha256": "b" * 64,
        "basal_sha256": "c" * 64,
        "candidate_tsv_sha256": "d" * 64,
        "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "control_perturbation": "control",
        "pert_col": "gene",
        "celltype_col": "cell",
        "batch_col": "batch",
        "seed": 42,
    }
    state_inference_receipt_path(output).write_text(json.dumps(payload))
    return output, payload


def read(path, **expected):
    return load_state_inference_receipt(
        path,
        **{
            "expected_seed": 42,
            "expected_checkpoint_sha256": "b" * 64,
            **expected,
        },
    )


def test_receipt_binds_actual_bytes_and_explicit_selected_identity(receipt):
    output, payload = receipt
    measured = read(output)
    assert measured.output_sha256 == payload["output_sha256"]
    with pytest.raises(ValueError, match="seed"):
        read(output, expected_seed=43)
    with pytest.raises(ValueError, match="checkpoint"):
        read(output, expected_checkpoint_sha256="e" * 64)
    output.write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        read(output)


@pytest.mark.parametrize(
    "key,value",
    [
        ("schema_version", True),
        ("schema_version", 2),
        ("seed", True),
        ("seed", -1),
        ("output_sha256", "not-a-digest"),
        ("basal_sha256", None),
        ("unexpected", "field"),
    ],
)
def test_malformed_receipt_is_rejected(receipt, key, value):
    output, payload = receipt
    payload[key] = value
    state_inference_receipt_path(output).write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        read(output)


def test_receipt_and_output_symlinks_are_rejected(receipt, tmp_path):
    output, _ = receipt
    linked = tmp_path / "linked.h5ad"
    linked.symlink_to(output)
    with pytest.raises(FileNotFoundError, match="symlink"):
        read(linked)
    document = state_inference_receipt_path(output)
    moved = tmp_path / "original.json"
    document.rename(moved)
    document.symlink_to(moved)
    with pytest.raises(FileNotFoundError, match="symlink"):
        read(output)
