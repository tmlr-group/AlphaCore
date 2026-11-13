"""Thin scoped HTTP client for native workspace operations; no domain policy."""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class WorkspaceError(RuntimeError):
    def __init__(self, status, detail):
        self.status = status
        super().__init__(detail)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, *args, **kwargs):
        return None


class WorkspaceClient:
    def __init__(self, base_url, *, workspace_id="local", token=None, timeout=30):
        url = urlsplit(base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError("workspace requires an http(s) URL without embedded credentials")
        if (
            not isinstance(workspace_id, str)
            or not workspace_id
            or "\n" in workspace_id
            or "\r" in workspace_id
        ):
            raise ValueError("workspace identity is required")
        if token is not None and (not isinstance(token, str) or "\n" in token or "\r" in token):
            raise ValueError("invalid workspace credential")
        self.base_url = base_url.rstrip("/")
        self.workspace_id, self.token, self.timeout = workspace_id, token, timeout
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def _request(self, path, arguments=None):
        headers = {"X-Workspace-Id": self.workspace_id, "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        raw = None
        if arguments is not None:
            raw = json.dumps(arguments, allow_nan=False).encode()
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError("workspace operation exceeds 8 MiB")
            headers["Content-Type"] = "application/json"
        request = Request(self.base_url + path, data=raw, headers=headers)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                body = response.read(32 * 1024 * 1024 + 1)
            if len(body) > 32 * 1024 * 1024:
                raise WorkspaceError(413, "workspace response exceeds the bounded client profile")
            return json.loads(body)
        except HTTPError as error:
            # Only the canonical public error, never headers or credential values.
            try:
                detail = json.loads(error.read(8192)).get("detail")
            except (ValueError, AttributeError):
                detail = None
            raise WorkspaceError(
                error.code,
                detail if isinstance(detail, str) else f"Workspace HTTP error {error.code}",
            ) from None
        except URLError as error:
            raise WorkspaceError(
                503,
                "Workspace transport unavailable; a mutation may require receipt reconciliation",
            ) from error

    def capabilities(self):
        return self._request("/api/research/operations")

    def execute(self, operation, arguments=None):
        if not isinstance(operation, str) or not operation:
            raise ValueError("operation is required")
        return self._request(
            "/api/research/operations/" + quote(operation, safe=""),
            {} if arguments is None else arguments,
        )
