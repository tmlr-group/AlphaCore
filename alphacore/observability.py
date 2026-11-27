"""Compatibility API for historical Diana observation batches."""

from alphacore import trace_encoding as _implementation
from alphacore.trace_encoding import MAX_BYTES as MAX_BYTES
from alphacore.trace_encoding import observation as observation


def envelope(observations, *, service_name="diana.native"):
    """Retain the historical default while the shared encoder requires an identity."""
    return _implementation.envelope(observations, service_name=service_name)


def __getattr__(name):
    return getattr(_implementation, name)
