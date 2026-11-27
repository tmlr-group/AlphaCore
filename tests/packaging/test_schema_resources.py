"""Canonical installed snapshots retain the existing wire schemas exactly."""

import hashlib
import json
from importlib.resources import files

import pytest

from alphacore.artifacts.schemas import Artifact
from alphacore.execution.tools.schemas import ToolCallRecord


@pytest.mark.parametrize(
    ("package", "filename", "model", "historical_sha256"),
    [
        (
            "alphacore.artifacts",
            "artifact.json",
            Artifact,
            "b13da459e3f50dbe1d86bfe9c4f6bf4b0336507b5573d827e02251330b7e49d6",
        ),
        (
            "alphacore.execution.tools",
            "tool_call_record.json",
            ToolCallRecord,
            "ec8cc45dc4e945fc22c10e6c62ac1209d0951beb05ad626da93f574147092a39",
        ),
    ],
)
def test_owned_snapshot_matches_generated_and_historical_schema(
    package, filename, model, historical_sha256
):
    raw = files(package).joinpath("json", filename).read_bytes()
    assert json.loads(raw) == model.model_json_schema()
    # This ownership migration deliberately makes no schema-format changes.
    assert hashlib.sha256(raw).hexdigest() == historical_sha256
