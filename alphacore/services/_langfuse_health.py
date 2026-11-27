"""Bounded readiness probes with no ambient proxies, redirects or secret argv."""

from __future__ import annotations

import json
from http.client import HTTPConnection, HTTPException

from alphacore.execution.container_runtime.podman_cli import PodmanError


def http_health(port, path, release=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        content = response.read(16385)
        if response.status != 200 or len(content) > 16384:
            return False
        if release is None:
            return True
        value = json.loads(content)
        return (
            isinstance(value, dict)
            and value.get("status") == "OK"
            and value.get("version") == release
        )
    except (HTTPException, OSError, ValueError):
        return False
    finally:
        connection.close()


def readiness(cli, services, config):
    results = {service["role"]: False for service in services}
    worker_probe = (
        'fetch("http://"+require("os").hostname()+":3030/").then(async r=>process.exit('
        'r.ok && (await r.json()).message.startsWith("Langfuse Worker API")?0:1))'
        ".catch(()=>process.exit(1))"
    )
    commands = {
        "postgres": ["pg_isready", "-U", "postgres"],
        "redis": ["redis-cli", "ping"],
        "clickhouse": [
            "clickhouse-client",
            "--config-file",
            "/run/profile/clickhouse-client.xml",
            "--query",
            "SELECT 1",
        ],
        "worker": ["node", "-e", worker_probe],
    }
    for service in services:
        role = service["role"]
        if not service["running"]:
            continue
        if role in commands:
            try:
                result = cli.exec(
                    service["id"],
                    commands[role],
                    timeout=5,
                    check=False,
                    **({"user": "0"} if role == "clickhouse" else {}),
                )
                results[role] = result.ok
            except PodmanError:
                pass
        elif role == "minio":
            results[role] = http_health(config["ports"]["media"], "/minio/health/live")
        elif role == "gateway":
            from alphacore.services._langfuse_config import service_name

            if not http_health(config["ai"]["gateway"]["port"], "/ready"):
                continue
            try:
                probe = cli.exec(
                    service["id"],
                    [
                        "wget",
                        "-qO",
                        "-",
                        "-T",
                        "3",
                        f"http://{service_name(config, 'pod')}:3000/api/public/health",
                    ],
                    timeout=5,
                    check=False,
                )
                value = json.loads(probe.stdout) if probe.ok and len(probe.stdout) <= 16384 else {}
                results[role] = (
                    value.get("status") == "OK"
                    and value.get("version") == config["image_lock"]["release"]
                )
            except (PodmanError, ValueError, AttributeError):
                pass
        else:
            results[role] = http_health(
                config["ports"]["web"],
                "/api/public/health?failIfDatabaseUnavailable=true",
                config["image_lock"]["release"],
            )
    return results
