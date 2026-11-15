"""Cold, bounded OTLP/HTTP transport and observations-first reads.

Callers own source identity, public projection, durable queues and reconciliation.
This transport makes one request, never follows redirects and never retries it.
"""

from __future__ import annotations

import base64
import json
import math
import re
from datetime import datetime
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlencode, urlsplit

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


def envelope(observations):
    if not isinstance(observations, list) or not 1 <= len(observations) <= 100:
        raise ValueError("OTLP batch requires 1–100 admitted observations")
    ids = [(row["traceId"], row["spanId"]) for row in observations]
    if len(set(ids)) != len(ids):
        raise ValueError("OTLP batch repeats an observation identity")
    body = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "diana.native"}}
                    ]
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


class ObservationTarget:
    def __init__(
        self, base_url, *, public_key_ref, secret_key_ref, resolve_credential, project_id, timeout=5
    ):
        url = urlsplit(base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError("Observation target requires a credential-free HTTP(S) base URL")
        if type(timeout) not in {float, int} or not 0 < timeout <= 30:
            raise ValueError("Observation timeout must be in (0,30] seconds")
        if not isinstance(project_id, str) or not 1 <= len(project_id) <= 128:
            raise ValueError("Observation target requires its server-owned project identity")
        url.port  # Validate before credential lookup or dispatch.
        if any(
            not isinstance(ref, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,127}", ref)
            for ref in (public_key_ref, secret_key_ref)
        ):
            raise ValueError("Observation credentials require server-owned environment references")
        self.url, self.timeout = url, timeout
        self.public_key_ref, self.secret_key_ref = public_key_ref, secret_key_ref
        self.resolve_credential = resolve_credential
        self.project_id = project_id

    def public_identity(self):
        return {
            "base_url": self.url.geturl(),
            "project_id": self.project_id,
            "public_key_ref": self.public_key_ref,
            "secret_key_ref": self.secret_key_ref,
        }

    def _request(self, method, path, body=None):
        values = [
            self.resolve_credential(ref) for ref in (self.public_key_ref, self.secret_key_ref)
        ]
        if any(not isinstance(v, str) or not v for v in values):
            raise ValueError("Observation credentials are unavailable")
        raw = (
            None
            if body is None
            else json.dumps(body, separators=(",", ":"), allow_nan=False).encode()
        )
        if raw is not None and len(raw) > MAX_BYTES:
            raise ValueError("Observation request exceeds 2 MiB")
        headers = {
            "Authorization": "Basic " + base64.b64encode(":".join(values).encode()).decode(),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-langfuse-ingestion-version": "4",
        }
        connection = (HTTPSConnection if self.url.scheme == "https" else HTTPConnection)(
            self.url.hostname, self.url.port, timeout=self.timeout
        )
        try:
            connection.request(method, self.url.path.rstrip("/") + path, body=raw, headers=headers)
            response = connection.getresponse()
            content = response.read(MAX_BYTES + 1)
            if len(content) > MAX_BYTES:
                return {"state": "unknown", "reason": "oversized_response"}
            if not 200 <= response.status < 300:
                return {
                    "state": "rejected"
                    if response.status in {400, 401, 403, 404, 405, 413, 415, 422}
                    else "unknown",
                    "http_status": response.status,
                }
            try:
                value = json.loads(content) if content else {}
            except ValueError:
                return {"state": "unknown", "reason": "invalid_response"}
            return {"state": "received", "body": value}
        except (OSError, HTTPException):
            return {"state": "unknown", "reason": "transport_completion_unknown"}
        finally:
            connection.close()

    def publish(self, body):
        result = self._request("POST", "/api/public/otel/v1/traces", body)
        if result["state"] != "received":
            return result
        value = result["body"]
        try:
            count = value.get("partialSuccess", {}).get("rejectedSpans", 0)
            if type(count) is not int and (not isinstance(count, str) or not count.isdigit()):
                raise ValueError("Invalid partial count")
            rejected = int(count)
        except (TypeError, ValueError, AttributeError):
            return {"state": "unknown", "reason": "invalid_partial_acceptance"}
        if rejected < 0:
            return {"state": "unknown", "reason": "invalid_partial_acceptance"}
        return {
            "state": "partial" if rejected else "accepted",
            "rejected_spans": rejected,
            "visibility": "reconciliation_required",
        }

    def project(self):
        """Confirm the current project-scoped credentials before outbound writes."""
        result = self._request("GET", "/api/public/projects")
        if result["state"] != "received":
            return result
        body = result["body"]
        data = body.get("data") if isinstance(body, dict) else None
        if (
            not isinstance(data, list)
            or len(data) != 1
            or not isinstance(data[0], dict)
            or data[0].get("id") != self.project_id
        ):
            return {"state": "rejected", "reason": "project_binding_mismatch"}
        return {"state": "verified", "project_id": self.project_id}

    def delete_trace(self, trace_id):
        """Admit one deletion; its acknowledgement is not deletion visibility."""
        _identity(trace_id, 32)
        result = self._request("DELETE", "/api/public/traces/" + trace_id)
        if result["state"] != "received":
            return result
        return {"state": "accepted", "visibility": "reconciliation_required"}

    def observations(
        self,
        *,
        from_time,
        to_time,
        trace_id,
        cursor=None,
        limit=100,
        fields="core,basic,io,metadata,usage",
    ):
        _identity(trace_id, 32)
        start, end = [
            datetime.fromisoformat(value.replace("Z", "+00:00")) for value in (from_time, to_time)
        ]
        if (
            start.tzinfo is None
            or end.tzinfo is None
            or not 0 < (end - start).total_seconds() <= 172800
        ):
            raise ValueError(
                "Observation query requires an explicit timezone-aware window of at most two days"
            )
        if (
            type(limit) is not int
            or not 1 <= limit <= 1000
            or not isinstance(fields, str)
            or len(fields) > 256
        ):
            raise ValueError("Invalid observation page admission")
        if cursor is not None and (not isinstance(cursor, str) or len(cursor) > 4096):
            raise ValueError("Invalid observation cursor")
        query = {
            "fromStartTime": from_time,
            "toStartTime": to_time,
            "traceId": trace_id,
            "fields": fields,
            "limit": limit,
        }
        if cursor is not None:
            query["cursor"] = cursor
        result = self._request("GET", "/api/public/v2/observations?" + urlencode(query))
        if result["state"] != "received":
            return result
        body = result["body"]
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("data"), list)
            or not isinstance(body.get("meta"), dict)
        ):
            return {"state": "unknown", "reason": "invalid_observation_page"}
        return {
            "state": "visible_page",
            "items": body["data"],
            "cursor": body["meta"].get("cursor"),
        }
