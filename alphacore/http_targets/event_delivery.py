"""Explicit server-owned HTTP destinations for bounded ID-only callouts."""

from __future__ import annotations

import hashlib
import hmac
import json
from copy import deepcopy
from urllib.parse import quote, urlsplit


class CalloutTargets:
    def __init__(self, targets=None, *, resolve_credential=None):
        self.targets = deepcopy(targets or {})
        self.resolve_credential = resolve_credential or (lambda _: "")
        for name, target in self.targets.items():
            if (
                not isinstance(name, str)
                or not name
                or not isinstance(target, dict)
                or set(target) != {"url", "credential_ref", "receipt_url"}
            ):
                raise ValueError("callout target requires url, credential_ref and receipt_url")
            if not isinstance(target["url"], str) or not isinstance(
                target["credential_ref"], (str, type(None))
            ):
                raise ValueError("callout URL and credential reference must be declared")
            for url in (target["url"], target["receipt_url"]):
                if url is None:
                    continue
                parsed = urlsplit(url)
                if (
                    parsed.scheme not in {"http", "https"}
                    or not parsed.hostname
                    or parsed.username
                    or parsed.password
                    or parsed.query
                    or parsed.fragment
                ):
                    raise ValueError("callout destination requires a credential-free http(s) URL")
            if (
                target["receipt_url"] is not None
                and urlsplit(target["receipt_url"]).netloc != urlsplit(target["url"]).netloc
            ):
                raise ValueError("callout receipts must use the configured destination's authority")

    def available(self):
        return [
            {"id": name, "receipt_reconciliation": target["receipt_url"] is not None}
            for name, target in self.targets.items()
        ]

    def fingerprint(self, target_id):
        target = self.targets.get(target_id)
        if target is None:
            raise ValueError("callout destination is not configured")
        return hashlib.sha256(
            json.dumps(target, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    def send(self, target_id, delivery_id, event):
        import httpx

        target = self.targets.get(target_id)
        if target is None:
            raise ValueError("callout destination is not configured")
        if not isinstance(event, dict) or set(event) - {
            "alert_id",
            "state",
            "window_end",
            "source_ids",
            "selection_truncated",
            "workspace_id",
            "event_type",
            "asset_id",
            "asset_kind",
            "asset_version",
            "asset_sha256",
        }:
            raise ValueError("callout payload must contain only admitted event/source identities")
        encoded = json.dumps(
            {"schema": "diana.callout.v1", "delivery_id": delivery_id, "event": event},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        if len(encoded) > 256 * 1024:
            raise ValueError("callout identity payload exceeds size limit")
        headers = {"Content-Type": "application/json", "Idempotency-Key": delivery_id}
        if target["credential_ref"]:
            secret = self.resolve_credential(target["credential_ref"])
            if not secret:
                raise ValueError("callout credential is unavailable")
            headers["X-Diana-Signature"] = hmac.new(
                secret.encode(), encoded, hashlib.sha256
            ).hexdigest()
        try:
            with httpx.Client(timeout=5.0, trust_env=False, follow_redirects=False) as client:
                with client.stream(
                    "POST", target["url"], content=encoded, headers=headers
                ) as response:
                    status = response.status_code
            return {
                "status": "sent" if 200 <= status < 300 else "failed",
                "http_status": status,
                "semantics": "transport_acknowledgement",
            }
        except httpx.HTTPError as exc:
            # A timeout/error is not proof that the receiver did nothing.
            return {
                "status": "unknown",
                "error_type": type(exc).__name__,
                "semantics": "reconcile_before_retry",
            }

    def reconcile(self, target_id, delivery_id):
        import httpx

        target = self.targets.get(target_id)
        if target is None or target["receipt_url"] is None:
            raise ValueError("destination has no admitted receipt-reconciliation endpoint")
        headers = {}
        if target["credential_ref"]:
            secret = self.resolve_credential(target["credential_ref"])
            if not secret:
                raise ValueError("callout credential is unavailable")
            headers["X-Diana-Signature"] = hmac.new(
                secret.encode(), ("receipt:" + delivery_id).encode(), hashlib.sha256
            ).hexdigest()
        try:
            with httpx.Client(timeout=5.0, trust_env=False, follow_redirects=False) as client:
                with client.stream(
                    "GET",
                    target["receipt_url"].rstrip("/") + "/" + quote(delivery_id, safe=""),
                    headers=headers,
                ) as response:
                    if response.status_code != 200:
                        return {"status": "unknown", "http_status": response.status_code}
                    content = b""
                    for chunk in response.iter_bytes():
                        content += chunk
                        if len(content) > 4096:
                            raise ValueError("callout receipt exceeds size limit")
            receipt = json.loads(content)
            if (
                not isinstance(receipt, dict)
                or set(receipt) != {"delivery_id", "accepted"}
                or receipt["delivery_id"] != delivery_id
                or type(receipt["accepted"]) is not bool
            ):
                raise ValueError("destination receipt does not match the admitted delivery")
            return {
                "status": "sent" if receipt["accepted"] else "not_accepted",
                "semantics": "receiver_receipt",
            }
        except httpx.HTTPError as exc:
            return {"status": "unknown", "error_type": type(exc).__name__}
