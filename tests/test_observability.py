"""Shared observation encoding keeps identities and size bounds explicit."""

import pytest

from alphacore.observability import envelope, observation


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
