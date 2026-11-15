"""Bounded response identities for a Langfuse Gateway, without provider routing.

Headers link a native physical request to an optional engine generation. They
do not prove ingestion or FULL/USAGE capture, and never replace native accounting.
"""

import re

_HEADERS = {
    "request_id": "langfuse-request-id",
    "trace_id": "langfuse-trace-id",
    "observation_id": "langfuse-observation-id",
    "organization_id": "langfuse-organization-id",
    "project_id": "langfuse-project-id",
    "provider": "langfuse-provider",
    "connection_id": "langfuse-provider-connection-id",
    "upstream_request_id": "x-request-id",
}


def gateway_response_identity(headers):
    """Return only bounded identity headers; discard unrelated/unsafe values."""
    if not callable(getattr(headers, "get", None)):
        return {}
    result = {}
    for name, header in _HEADERS.items():
        value = headers.get(header)
        if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,256}", value):
            result[name] = value
    return result if "request_id" in result else {}
