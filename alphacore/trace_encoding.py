"""Bounded OpenTelemetry span encoding for observation batches."""

from __future__ import annotations

import json
import math
import re

MAX_BYTES = 2 * 1024 * 1024


def _identity(value, size):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[0-9a-f]{" + str(size) + "}", value)
        or not int(value, 16)
    ):
        raise ValueError("Observation IDs require nonzero lowercase hexadecimal identities")
    return value


def _value(value, depth=0):
    if depth > 8:
        raise ValueError("OTLP attribute nesting exceeds eight levels")
    if isinstance(value, str):
        return {"stringValue": value}
    if type(value) is bool:
        return {"boolValue": value}
    if type(value) is int and -(2**63) <= value < 2**63:
        return {"intValue": str(value)}
    if type(value) is float and math.isfinite(value):
        return {"doubleValue": value}
    if isinstance(value, list) and len(value) <= 128:
        return {"arrayValue": {"values": [_value(v, depth + 1) for v in value]}}
    if isinstance(value, dict) and len(value) <= 64 and all(isinstance(k, str) for k in value):
        return {
            "kvlistValue": {
                "values": [{"key": k, "value": _value(v, depth + 1)} for k, v in value.items()]
            }
        }
    raise ValueError("Unsupported or unavailable OTLP attribute; omit missing values")


def observation(*, trace_id, span_id, name, start_ns, end_ns, attributes, parent_id=None):
    _identity(trace_id, 32)
    _identity(span_id, 16)
    if parent_id is not None:
        _identity(parent_id, 16)
        if parent_id == span_id:
            raise ValueError("An observation cannot parent itself")
    if not isinstance(name, str) or not 1 <= len(name) <= 512:
        raise ValueError("Observation name requires 1–512 characters")
    if type(start_ns) is not int or type(end_ns) is not int or not 0 < start_ns <= end_ns < 2**64:
        raise ValueError("OTLP requires explicit ordered nanosecond timestamps")
    if not isinstance(attributes, dict) or len(attributes) > 64:
        raise ValueError("Observation supports at most 64 explicit attributes")
    for key in attributes:
        if (
            not isinstance(key, str)
            or not key
            or any(part in {"__proto__", "prototype", "constructor"} for part in key.split("."))
        ):
            raise ValueError("Unsafe OTLP attribute key")
    return {
        "traceId": trace_id,
        "spanId": span_id,
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns),
        **({"parentSpanId": parent_id} if parent_id else {}),
        "attributes": [{"key": key, "value": _value(value)} for key, value in attributes.items()],
    }


def envelope(observations, *, service_name="diana.native"):
    """Encode spans with the application's explicit service identity.

    The historical default preserves existing callers and persisted Diana
    batches. Applications sharing this encoder should pass their service name.
    """
    if not isinstance(service_name, str) or not service_name.strip() or len(service_name) > 512:
        raise ValueError("OTLP service name requires 1–512 nonblank characters")
    if not isinstance(observations, list) or not 1 <= len(observations) <= 100:
        raise ValueError("OTLP batch requires 1–100 admitted observations")
    ids = [(row["traceId"], row["spanId"]) for row in observations]
    if len(set(ids)) != len(ids):
        raise ValueError("OTLP batch repeats an observation identity")
    body = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": service_name}}]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "alphacore.observability", "version": "1"},
                        "spans": observations,
                    }
                ],
            }
        ]
    }
    raw = json.dumps(body, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("OTLP batch exceeds its 2 MiB admission")
    return body
