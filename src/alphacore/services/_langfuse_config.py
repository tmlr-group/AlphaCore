"""Pinned optional engine inputs and private service configuration.

Configuration follows langfuse/langfuse@be1ddf5 docker-compose.yml (MIT).
Runtime and result ownership remain with their native Core/Diana consumers.
"""

from __future__ import annotations

import re
import secrets
from uuid import uuid4

ROLES = ("postgres", "redis", "clickhouse", "minio", "worker", "web")
VOLUMES = {
    "postgres": "/var/lib/postgresql/data",
    "redis": "/data",
    "clickhouse": "/var/lib/clickhouse",
    "minio": "/data",
}
MIB = 1024 * 1024
SECRET_FIELDS = frozenset(
    {
        "postgres",
        "redis",
        "clickhouse",
        "minio",
        "salt",
        "encryption",
        "session",
        "password",
        "public_key",
        "secret_key",
        "org_id",
        "project_id",
    }
)


def service_name(config, role):
    return f"alphacore-lf-{config['id'][:16]}-{role}"


def validate_lock(lock):
    if (
        not isinstance(lock, dict)
        or set(lock) != {"schema", "release", "images"}
        or lock["schema"] != "alphacore.langfuse-images.v1"
        or lock["release"] not in {"4.76.0", "4.77.0", "4.80.0"}
        or not isinstance(lock["images"], dict)
        or set(lock["images"]) != set(ROLES)
    ):
        raise ValueError("Engine requires an exact six-service supported Langfuse image lock")
    for image in lock["images"].values():
        if not isinstance(image, str) or not re.fullmatch(
            r"[a-zA-Z0-9./_:-]+@sha256:[0-9a-f]{64}", image
        ):
            raise ValueError("Every engine image must have an immutable registry digest")
    return lock


def validate_ports(web_port, media_port):
    if (
        any(type(port) is not int or not 1024 <= port <= 65535 for port in (web_port, media_port))
        or web_port == media_port
    ):
        raise ValueError("Engine ports must be distinct unprivileged TCP ports")


def new_config(lock, web_port, media_port, *, ai=None):
    validate_lock(lock)
    validate_ports(web_port, media_port)
    config = {
        "schema": "alphacore.langfuse-profile.v1",
        "id": uuid4().hex,
        "image_lock": lock,
        "ports": {"web": web_port, "media": media_port},
        "autostart": False,
        "telemetry": False,
        "models": False,
        "gateway": False,
        "halo": False,
        "smtp": False,
        "enterprise": False,
    }
    if ai is not None:
        import copy

        from alphacore.services._langfuse_ai import validate_ai

        config.update(
            schema="alphacore.langfuse-profile.v2",
            ai=copy.deepcopy(
                validate_ai(ai, release=lock["release"], ports=(web_port, media_port))
            ),
            models=ai["halo"] is not None or ai["gateway"] is not None,
            halo=ai["halo"] is not None,
            gateway=ai["gateway"] is not None,
        )
    return config


def new_secrets():
    return {
        **{
            name: secrets.token_hex(32)
            for name in (
                "postgres",
                "redis",
                "clickhouse",
                "minio",
                "salt",
                "encryption",
                "session",
                "password",
            )
        },
        "public_key": "pk-lf-" + str(uuid4()),
        "secret_key": "sk-lf-" + secrets.token_hex(32),
        "org_id": str(uuid4()),
        "project_id": str(uuid4()),
    }


def environment(config, values):
    endpoint = "http://127.0.0.1:9002"
    common = {
        "NEXTAUTH_URL": f"http://127.0.0.1:{config['ports']['web']}",
        "DATABASE_URL": f"postgresql://postgres:{values['postgres']}@127.0.0.1:5432/postgres",
        "SALT": values["salt"],
        "ENCRYPTION_KEY": values["encryption"],
        "TELEMETRY_ENABLED": "false",
        "LANGFUSE_ENABLE_EXPERIMENTAL_FEATURES": "false",
        "CLICKHOUSE_MIGRATION_URL": "clickhouse://127.0.0.1:9000",
        "CLICKHOUSE_URL": "http://127.0.0.1:8123",
        "CLICKHOUSE_USER": "clickhouse",
        "CLICKHOUSE_PASSWORD": values["clickhouse"],
        "CLICKHOUSE_CLUSTER_ENABLED": "false",
        "REDIS_HOST": "127.0.0.1",
        "REDIS_PORT": "6379",
        "REDIS_AUTH": values["redis"],
        "REDIS_TLS_ENABLED": "false",
        "LANGFUSE_IN_APP_AGENT_ENABLED": "false",
        "LANGFUSE_AI_GATEWAY_ENABLED": "false",
        "LANGFUSE_AI_GATEWAY_DEPLOYED": "false",
        "LANGFUSE_S3_BATCH_EXPORT_ENABLED": "false",
        "SMTP_CONNECTION_URL": "",
    }
    for scope in ("EVENT", "MEDIA"):
        prefix = f"LANGFUSE_S3_{scope}_UPLOAD_"
        common.update(
            {
                prefix + "BUCKET": "langfuse",
                prefix + "REGION": "auto",
                prefix + "ACCESS_KEY_ID": "minio",
                prefix + "SECRET_ACCESS_KEY": values["minio"],
                prefix + "ENDPOINT": endpoint,
                prefix + "FORCE_PATH_STYLE": "true",
                prefix + "PREFIX": "events/" if scope == "EVENT" else "media/",
            }
        )
    web = {
        **common,
        "PORT": "3000",
        "NEXTAUTH_SECRET": values["session"],
        "LANGFUSE_S3_MEDIA_UPLOAD_ENDPOINT": f"http://127.0.0.1:{config['ports']['media']}",
        "LANGFUSE_S3_MEDIA_UPLOAD_INTERNAL_ENDPOINT": endpoint,
        "LANGFUSE_INIT_ORG_ID": values["org_id"],
        "LANGFUSE_INIT_ORG_NAME": "Native workspace",
        "LANGFUSE_INIT_PROJECT_ID": values["project_id"],
        "LANGFUSE_INIT_PROJECT_NAME": "Diana mirror",
        "LANGFUSE_INIT_PROJECT_PUBLIC_KEY": values["public_key"],
        "LANGFUSE_INIT_PROJECT_SECRET_KEY": values["secret_key"],
        "LANGFUSE_INIT_USER_EMAIL": "operator@localhost.invalid",
        "LANGFUSE_INIT_USER_NAME": "Local operator",
        "LANGFUSE_INIT_USER_PASSWORD": values["password"],
    }
    environments = {
        "worker": {**common, "PORT": "3030"},
        "web": web,
        "postgres": {"POSTGRES_PASSWORD": values["postgres"], "POSTGRES_DB": "postgres"},
        "redis": {"REDISCLI_AUTH": values["redis"]},
        "clickhouse": {
            "CLICKHOUSE_DB": "default",
            "CLICKHOUSE_USER": "clickhouse",
            "CLICKHOUSE_PASSWORD": values["clickhouse"],
        },
        "minio": {"MINIO_ROOT_USER": "minio", "MINIO_ROOT_PASSWORD": values["minio"]},
    }
    from alphacore.services._langfuse_ai import configure_environment

    return configure_environment(config, environments)


def process(role):
    if role == "redis":
        return {"entrypoint": "redis-server", "command": ["/run/profile/redis.conf"], "user": "0"}
    if role == "minio":
        return {
            "entrypoint": "sh",
            "command": [
                "-c",
                "mkdir -p /data/langfuse && exec minio server "
                '--address ":9002" --console-address ":9003" /data',
            ],
        }
    return {}
