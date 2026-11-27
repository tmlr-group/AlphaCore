"""Shared observation encoding keeps identities and size bounds explicit."""

import subprocess
import sys

import pytest

from alphacore import trace_encoding
from alphacore.observability import envelope, observation


@pytest.mark.parametrize("reverse", [False, True])
def test_legacy_import_order_preserves_observation_batches(reverse):
    names = ["alphacore.observability", "alphacore.trace_encoding"]
    if reverse:
        names.reverse()
    code = """
import importlib
import sys
for name in sys.argv[1:]:
    importlib.import_module(name)
old = importlib.import_module('alphacore.observability')
new = importlib.import_module('alphacore.trace_encoding')
assert old.observation is new.observation
assert old.MAX_BYTES == new.MAX_BYTES
row = old.observation(trace_id='a' * 32, span_id='b' * 16, name='recorded',
                      start_ns=1, end_ns=2, attributes={})
assert old.envelope([row]) == new.envelope([row], service_name='diana.native')
"""
    subprocess.run([sys.executable, "-I", "-c", code, *names], check=True)


def test_explicit_service_identity_and_legacy_batch_compatibility():
    row = observation(
        trace_id="a" * 32,
        span_id="b" * 16,
        name="application observation",
        start_ns=1,
        end_ns=2,
        attributes={},
    )
    assert envelope([row]) == envelope([row], service_name="diana.native")
    assert envelope([row]) == trace_encoding.envelope([row], service_name="diana.native")
    encoded = trace_encoding.envelope([row], service_name="apollo.task-service")
    resource = encoded["resourceSpans"][0]
    assert resource["resource"]["attributes"] == [
        {"key": "service.name", "value": {"stringValue": "apollo.task-service"}}
    ]
    assert resource["scopeSpans"][0]["spans"] == [row]


def test_shared_encoder_requires_the_caller_to_supply_service_identity():
    with pytest.raises(TypeError, match="service_name"):
        trace_encoding.envelope([])
    assert observation is trace_encoding.observation


@pytest.mark.parametrize("name", [None, "", " ", "x" * 513])
def test_invalid_service_identity_is_rejected(name):
    with pytest.raises(ValueError, match="OTLP service name"):
        envelope([], service_name=name)


def test_batch_rejects_duplicate_ids_and_oversized_attributes():
    def span(attributes):
        return observation(
            trace_id="a" * 32,
            span_id="b" * 16,
            name="local observation",
            start_ns=1,
            end_ns=2,
            attributes=attributes,
        )

    row = span({"public": "value"})
    spans = envelope([row])["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert spans == [row]
    with pytest.raises(ValueError, match="repeats"):
        envelope([row, row])
    with pytest.raises(ValueError, match="2 MiB"):
        envelope([span({"public": "x" * (2 * 1024**2)})])
    with pytest.raises(ValueError, match="Unsafe"):
        span({"test.__proto__": "value"})
