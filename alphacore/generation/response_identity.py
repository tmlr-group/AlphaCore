"""Bounded request identities from OpenAI-compatible response headers."""

import re

_REQUEST_ID = re.compile(r"[a-zA-Z0-9_.:/-]{1,256}")


def response_identity(headers):
    if not callable(getattr(headers, "get", None)):
        return {}
    result = {}
    for field, header in (
        ("request_id", "x-request-id"),
        ("upstream_request_id", "x-upstream-request-id"),
    ):
        value = headers.get(header)
        if isinstance(value, str) and _REQUEST_ID.fullmatch(value):
            result[field] = value
    return result if "request_id" in result else {}
