"""Explicit beta configuration for the pinned local Langfuse service profile.

Only Core's existing service owner starts/stops these processes. Credentials
remain operator-owned environment references; preparation and status are cold.
"""

from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlsplit

# Linux amd64 manifest of langfuse/ai-gateway:4.80.0, MIT, paired with web 4.80.0.
GATEWAY_IMAGE = (
    "docker.io/langfuse/ai-gateway@sha256:"
    "dab862262c3b3ed7447906c412d18dc75625607deb148afd0910cd7a8d989de6"
)


def _reference(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,127}", value):
        raise ValueError("AI credentials require an operator environment reference")


def validate_ai(value, *, release, ports):
    if (
        release != "4.80.0"
        or not isinstance(value, dict)
        or set(value) != {"schema", "halo", "gateway", "allowed_hosts", "private_ips"}
        or value["schema"] != "alphacore.langfuse-ai.v1"
        or (value["halo"] is None and value["gateway"] is None)
    ):
        raise ValueError("AI beta requires an explicit supported 4.80.0 profile")
    hosts, private = value["allowed_hosts"], value["private_ips"]
    if (
        not isinstance(hosts, list)
        or not 1 <= len(hosts) <= 16
        or any(
            not isinstance(h, str) or not re.fullmatch(r"[a-zA-Z0-9.-]{1,253}", h) for h in hosts
        )
        or not isinstance(private, list)
        or len(private) > 16
        or any(not isinstance(p, str) for p in private)
    ):
        raise ValueError("AI provider egress requires bounded exact hosts and private IPs")
    if len(set(hosts)) != len(hosts) or len(set(private)) != len(private):
        raise ValueError("AI egress entries must be unique")
    for address in private:
        parsed = ipaddress.ip_address(address)
        if (
            not (parsed.is_private or parsed.is_loopback)
            or parsed.is_unspecified
            or parsed.is_multicast
        ):
            raise ValueError("Private IP admission must name a private or loopback address")
    halo = value["halo"]
    if halo is not None:
        if not isinstance(halo, dict) or set(halo) != {"model", "base_url", "credential_ref"}:
            raise ValueError("Halo requires an explicit OpenAI-compatible chat profile")
        _reference(halo["credential_ref"])
        if (
            not isinstance(halo["model"], str)
            or not re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,256}", halo["model"])
            or not isinstance(halo["base_url"], str)
        ):
            raise ValueError("Halo requires a bounded model and provider URL")
        endpoint = urlsplit(halo["base_url"])
        if endpoint.port is not None and not 1 <= endpoint.port <= 65535:
            raise ValueError("Halo endpoint port is invalid")
        if (
            endpoint.scheme not in {"https", "http"}
            or endpoint.hostname not in hosts
            or endpoint.username
            or endpoint.password
            or endpoint.query
            or endpoint.fragment
            or not endpoint.path.rstrip("/").endswith("/v1")
            or any(c in halo["base_url"] for c in "\r\n\x00")
        ):
            raise ValueError("Halo endpoint must be a credential-free allowed /v1 URL")
        if endpoint.scheme == "http" and endpoint.hostname not in private:
            raise ValueError("Plain HTTP is restricted to explicitly admitted local IPs")
    gateway = value["gateway"]
    if gateway is not None:
        if not isinstance(gateway, dict) or set(gateway) != {
            "port",
            "service_key_ref",
            "jwt_private_key_ref",
        }:
            raise ValueError("Gateway requires its port and two operator credential references")
        if type(gateway["port"]) is not int or not 1024 <= gateway["port"] <= 65535:
            raise ValueError("Gateway requires an unprivileged port")
        if gateway["port"] in (*ports, 3000, 3030, 5432, 6379, 8123, 9000, 9002, 9003):
            raise ValueError("Gateway port conflicts with a service port")
        _reference(gateway["service_key_ref"])
        _reference(gateway["jwt_private_key_ref"])
        if gateway["service_key_ref"] == gateway["jwt_private_key_ref"]:
            raise ValueError("Gateway service and signing credentials must be distinct")
    return value


def _secret(reference, *, pem=False):
    value = os.environ.get(reference)
    if not isinstance(value, str) or not value or len(value.encode()) > 16384:
        raise ValueError("An AI credential reference is missing or exceeds its limit")
    if pem:
        value = value.replace("\r\n", "\n").strip().replace("\n", "\\n")
        if not re.fullmatch(
            r"-----BEGIN (EC )?PRIVATE KEY-----\\n[A-Za-z0-9+/=\\n]+"
            r"\\n-----END (EC )?PRIVATE KEY-----",
            value,
        ):
            raise ValueError("Gateway signing credential requires a private PEM key")
    elif any(c in value for c in "\r\n\x00"):
        raise ValueError("AI credentials must not contain environment-file delimiters")
    return value


def configure_environment(config, environments):
    from alphacore.services._langfuse_config import service_name

    ai = config.get("ai")
    if ai is None:
        return environments
    policy = {
        "LANGFUSE_LLM_CONNECTION_ALLOWED_HOSTS": ",".join(ai["allowed_hosts"]),
        "LANGFUSE_LLM_CONNECTION_WHITELISTED_IPS": ",".join(ai["private_ips"]),
    }
    for role in ("web", "worker"):
        environments[role].update(policy)
    internal_host = service_name(config, "pod")
    if ai["halo"] is not None:
        halo = ai["halo"]
        shared = {
            "LANGFUSE_IN_APP_AGENT_ENABLED": "true",
            "LANGFUSE_AI_PROVIDER": "openai",
            "LANGFUSE_AI_MODEL": halo["model"],
            "LANGFUSE_AI_SMALL_MODEL": halo["model"],
            "LANGFUSE_AI_BASE_URL": halo["base_url"],
            "LANGFUSE_AI_API_KEY": _secret(halo["credential_ref"]),
            "LANGFUSE_AI_USE_RESPONSES_API": "false",
            "LANGFUSE_IN_APP_AGENT_RUN_QUEUE_PROCESSING_CONCURRENCY": "1",
            "LANGFUSE_IN_APP_AGENT_MAX_ACTIVE_RUNS_PER_USER": "1",
            "LANGFUSE_IN_APP_AGENT_MAX_ACTIVE_RUNS_PER_ORG": "1",
            "LANGFUSE_IN_APP_AGENT_RETENTION_CLEANER_ENABLED": "false",
        }
        for role in ("web", "worker"):
            environments[role].update(shared)
        environments["worker"]["LANGFUSE_MCP_BASE_URL"] = f"http://{internal_host}:3000"
        environments["web"]["LANGFUSE_MCP_ALLOWED_HOSTS"] = internal_host
    if ai["gateway"] is not None:
        gateway = ai["gateway"]
        service_key = _secret(gateway["service_key_ref"])
        environments["web"].update(
            LANGFUSE_AI_GATEWAY_ENABLED="true",
            LANGFUSE_AI_GATEWAY_DEPLOYED="true",
            LANGFUSE_AI_GATEWAY_SERVICE_KEY=service_key,
            LANGFUSE_AI_GATEWAY_JWT_PRIVATE_KEY=_secret(gateway["jwt_private_key_ref"], pem=True),
            LANGFUSE_AI_GATEWAY_PUBLIC_URL=f"http://127.0.0.1:{gateway['port']}",
        )
        environments["gateway"] = {
            **policy,
            "LANGFUSE_AI_GATEWAY_WEB_URL": f"http://{internal_host}:3000",
            "LANGFUSE_AI_GATEWAY_ALLOW_HTTP_WEB_URL": "true",
            "LANGFUSE_AI_GATEWAY_SERVICE_KEY": service_key,
            "LANGFUSE_AI_GATEWAY_LISTEN_ADDRESS": f"0.0.0.0:{gateway['port']}",
            "LANGFUSE_LOG_LEVEL": "warn",
        }
    return environments


def service_images(config):
    images = dict(config["image_lock"]["images"])
    if config.get("ai", {}).get("gateway") is not None:
        images["gateway"] = GATEWAY_IMAGE
    return images
