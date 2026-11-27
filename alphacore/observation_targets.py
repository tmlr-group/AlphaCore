"""Server-owned observation project bindings and their protected credentials."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy

from alphacore.observability import ObservationTarget


class ObservationTargets:
    def __init__(self, targets=None, *, resolve_credential=None):
        if targets is not None and (not isinstance(targets, dict) or len(targets) > 20):
            raise ValueError("Observation targets require at most twenty server-owned bindings")
        self.targets = deepcopy(targets or {})
        self.resolve_credential = resolve_credential or (lambda _: "")
        for name, spec in self.targets.items():
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name)
                or not isinstance(spec, dict)
                or set(spec) != {"base_url", "project_id", "public_key_ref", "secret_key_ref"}
            ):
                raise ValueError(
                    "Observation binding requires a target URL, project and key references"
                )
            self.target(name)

    def target(self, name, *, timeout=5):
        if not isinstance(name, str) or name not in self.targets:
            raise ValueError("Observation destination is not granted to this workspace")
        return ObservationTarget(
            **self.targets[name], resolve_credential=self.resolve_credential, timeout=timeout
        )

    def fingerprint(self, name):
        identity = self.target(name).public_identity()
        return hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    def available(self):
        return [
            {"id": name, "profile": "otlp-http-json-v4", "project_id": spec["project_id"]}
            for name, spec in self.targets.items()
        ]

    def projection_policy(self):
        values = [
            self.resolve_credential(spec[key])
            for spec in self.targets.values()
            for key in ("public_key_ref", "secret_key_ref")
        ]

        def mask(value):
            if isinstance(value, str):
                for secret in values:
                    if isinstance(secret, str) and len(secret) >= 8:
                        value = value.replace(secret, "<redacted>")
            elif isinstance(value, list):
                return [mask(item) for item in value]
            elif isinstance(value, dict):
                return {key: mask(item) for key, item in value.items()}
            return value

        return mask
