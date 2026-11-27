"""Server-owned grants for workspace provider credentials and transport targets."""

from __future__ import annotations

from urllib.parse import urlsplit

from alphacore.security.accounts_and_permissions import AccessDenied


def _endpoint(value):
    if not isinstance(value, str):
        raise ValueError("provider endpoint must be text")
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("provider endpoint requires a credential-free http(s) URL")
    return value.rstrip("/")


class ProviderGrants:
    """Only the local server operator can configure these grants.

    Workspace administrators can author connection versions within a grant.
    A credential reference alone never authorizes sending that credential to
    an arbitrary URL or model selected in an HTTP request.
    """

    def __init__(self, profiles):
        import copy

        if not isinstance(profiles, list) or len(profiles) > 100:
            raise ValueError("workspace provider grants require at most 100 profiles")
        self._profiles = copy.deepcopy(profiles)
        for profile in self._profiles:
            if not isinstance(profile, dict) or set(profile) != {
                "name",
                "base_url",
                "model",
                "credential_ref",
                "allowed_models",
                "capabilities",
            }:
                raise ValueError("provider grant requires the complete connection profile")
            _endpoint(profile["base_url"])
            if (
                not isinstance(profile["credential_ref"], str)
                or not profile["credential_ref"]
                or not isinstance(profile["allowed_models"], list)
                or not profile["allowed_models"]
                or any(not isinstance(m, str) or not m for m in profile["allowed_models"])
                or profile["model"] not in profile["allowed_models"]
            ):
                raise ValueError(
                    "provider grant requires an explicit credential reference and allowed models"
                )
            caps = profile["capabilities"]
            if (
                not isinstance(caps, dict)
                or set(caps) != {"stream", "tools", "structured_output"}
                or any(type(v) is not bool for v in caps.values())
            ):
                raise ValueError("provider grant capability flags must be explicit booleans")

    def public_profiles(self):
        import copy

        return copy.deepcopy(self._profiles)

    def allows_credential(self, reference):
        return any(p["credential_ref"] == reference for p in self._profiles)

    def require_connection(self, connection):
        required = {"name", "base_url", "model", "credential_ref", "allowed_models", "capabilities"}
        if (
            not isinstance(connection, dict)
            or set(connection) != required
            or not isinstance(connection["capabilities"], dict)
            or set(connection["capabilities"]) != {"stream", "tools", "structured_output"}
            or any(type(value) is not bool for value in connection["capabilities"].values())
            or not isinstance(connection["allowed_models"], list)
            or any(not isinstance(model, str) for model in connection["allowed_models"])
        ):
            raise ValueError("connection fields do not match the server-granted profile contract")
        endpoint = _endpoint(connection["base_url"])
        for profile in self._profiles:
            if (
                profile["credential_ref"] != connection["credential_ref"]
                or _endpoint(profile["base_url"]) != endpoint
            ):
                continue
            if connection["model"] not in profile["allowed_models"] or not set(
                connection["allowed_models"]
            ) <= set(profile["allowed_models"]):
                continue
            if any(
                value and not profile["capabilities"].get(name)
                for name, value in connection["capabilities"].items()
            ):
                continue
            return
        raise AccessDenied(
            "Connection endpoint, model, credential and capabilities "
            "exceed this workspace's server grant"
        )
