"""Server-owned immutable HTTP object destinations; importing starts no service."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from urllib.parse import urlsplit


class ObjectStoreTargets:
    """A bounded PUT/HEAD adapter with digest reconciliation and no redirects.

    The admitted receiver must honor If-None-Match: * and return the stored
    X-Diana-SHA256 and Content-Length on HEAD. This is an explicit HTTP profile,
    not an assertion of S3/IAM or upstream enterprise capability.
    """

    def __init__(self, targets=None, *, resolve_credential=None):
        self.targets = deepcopy(targets or {})
        self.resolve_credential = resolve_credential or (lambda _: "")
        for name, target in self.targets.items():
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name)
                or not isinstance(target, dict)
                or set(target) != {"url", "credential_ref"}
                or not isinstance(target["url"], str)
                or not isinstance(target["credential_ref"], str)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", target["credential_ref"])
            ):
                raise ValueError(
                    "object destination requires a URL and dedicated credential reference"
                )
            parsed = urlsplit(target["url"])
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("object destination requires a credential-free http(s) URL")

    def available(self):
        return [{"id": name, "profile": "http-immutable-v1"} for name in self.targets]

    def fingerprint(self, target_id):
        return hashlib.sha256(
            json.dumps(self._target(target_id), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    def _target(self, target_id):
        if not isinstance(target_id, str) or target_id not in self.targets:
            raise ValueError("object destination is not configured")
        return self.targets[target_id]

    def mask(self, value):
        return self.projection_policy()(value)

    def projection_policy(self):
        """Resolve dedicated secrets once for a bounded projection operation."""
        secrets = [self.resolve_credential(t["credential_ref"]) for t in self.targets.values()]

        def apply(item):
            if isinstance(item, str):
                for secret in secrets:
                    if isinstance(secret, str) and len(secret) >= 8:
                        item = item.replace(secret, "<redacted>")
            elif isinstance(item, list):
                return [apply(v) for v in item]
            elif isinstance(item, dict):
                return {key: apply(v) for key, v in item.items()}
            return item

        return apply

    def put(self, target_id, *, key, content):
        """Verify existing bytes or publish once, then verify remote identity.

        An uncertain transport result is safe to resume with the same key and
        digest. No different content may replace an existing object.
        """
        import httpx

        target = self._target(target_id)
        if (
            not isinstance(key, str)
            or len(key) > 512
            or not all(
                re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?", p) for p in key.split("/")
            )
            or not isinstance(content, bytes)
            or len(content) > 16 * 1024 * 1024
        ):
            raise ValueError("object key or content exceeds the admitted bounds")
        secret = self.resolve_credential(target["credential_ref"])
        if not isinstance(secret, str) or len(secret) < 8 or "\n" in secret or "\r" in secret:
            raise ValueError("object destination credential is unavailable")
        sha256 = hashlib.sha256(content).hexdigest()
        url = target["url"].rstrip("/") + "/" + key
        headers = {"Authorization": "Bearer " + secret}
        expected = {"sha256": sha256, "bytes": len(content), "key": key}
        try:
            with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:

                def head():
                    with client.stream("HEAD", url, headers=headers) as response:
                        status = response.status_code
                        digest = response.headers.get("X-Diana-SHA256")
                        length = response.headers.get("Content-Length")
                    if status == 404:
                        return False
                    if status != 200:
                        raise ValueError("object receiver HEAD did not confirm stored identity")
                    if digest != sha256 or length != str(len(content)):
                        raise ValueError("object receiver contains a conflicting digest or length")
                    return True

                if head():
                    return {**expected, "status": "verified", "reused": True}
                with client.stream(
                    "PUT",
                    url,
                    content=content,
                    headers={
                        **headers,
                        "Content-Type": "application/json",
                        "If-None-Match": "*",
                        "X-Diana-SHA256": sha256,
                    },
                ) as response:
                    status = response.status_code
                if status not in {200, 201, 204, 412}:
                    return {**expected, "status": "failed", "http_status": status}
                if not head():
                    return {**expected, "status": "unknown"}
                return {**expected, "status": "verified", "reused": status == 412}
        except httpx.HTTPError as error:
            # The receiver may have committed bytes before losing its reply.
            return {**expected, "status": "unknown", "error_type": type(error).__name__}
