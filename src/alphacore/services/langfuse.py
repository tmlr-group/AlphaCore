"""Explicit, rootless six-service Langfuse profile under Core infrastructure.

Importing or preparing a profile starts nothing. Services use immutable images,
private env files and owned volumes; all published ports bind loopback.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from importlib.resources import files
from pathlib import Path

from alphacore.execution.container_runtime.podman_cli import PodmanCLI
from alphacore.services._langfuse_config import (
    MIB,
    ROLES,
    SECRET_FIELDS,
    VOLUMES,
    environment,
    new_config,
    new_secrets,
    process,
    validate_lock,
    validate_ports,
)
from alphacore.services._langfuse_health import readiness
from alphacore.storage import FileLease, atomic_bytes, atomic_json, read_bytes

LABEL = "dev.alphacore.langfuse-profile"


class LangfuseProfile:
    def __init__(self, directory, *, cli=None):
        path = Path(directory).expanduser().absolute()
        if any(item.is_symlink() for item in (path, *path.parents)):
            raise ValueError("Service profile must not use symbolic links")
        self.directory = path
        self.cli = cli or PodmanCLI()

    def initialize(self, image_lock=None, *, web_port=19300, media_port=19090):
        if image_lock is None:
            image_lock = json.loads(
                files("alphacore.services").joinpath("langfuse-images.json").read_text()
            )
        config = new_config(image_lock, web_port, media_port)
        return self._prepare(config)

    def _prepare(self, config, *, restore_progress=None):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        atomic_json(self.directory / "secrets.json", new_secrets())
        if restore_progress is not None:
            atomic_json(self.directory / "restore.json", restore_progress)
        # Publish a readable profile only after the restore admission barrier exists.
        atomic_json(self.directory / "profile.json", config)
        return {"id": config["id"], "state": "prepared", "autostart": False}

    def config(self):
        config = json.loads(read_bytes(self.directory, "profile.json", limit=64 * 1024))
        required = {
            "schema",
            "id",
            "image_lock",
            "ports",
            "autostart",
            "telemetry",
            "models",
            "gateway",
            "halo",
            "smtp",
            "enterprise",
        }
        if (
            not isinstance(config, dict)
            or set(config) != required
            or config["schema"] != "alphacore.langfuse-profile.v1"
            or not isinstance(config["id"], str)
            or not re.fullmatch(r"[0-9a-f]{32}", config["id"])
            or any(
                config[key] is not False
                for key in required - {"schema", "id", "image_lock", "ports"}
            )
        ):
            raise ValueError("Unsupported optional engine profile")
        if not isinstance(config["ports"], dict) or set(config["ports"]) != {"web", "media"}:
            raise ValueError("Invalid engine port configuration")
        validate_lock(config["image_lock"])
        validate_ports(config["ports"]["web"], config["ports"]["media"])
        return config

    @staticmethod
    def _name(config, role):
        return f"alphacore-lf-{config['id'][:16]}-{role}"

    @staticmethod
    def _owned(data, config, *, container=False):
        labels = data.get("Config", {}).get("Labels", {}) if container else data.get("Labels", {})
        if not isinstance(labels, dict) or labels.get(LABEL) != config["id"]:
            raise PermissionError("Service resource does not belong to this profile")

    def _container(self, config, role):
        result = self.cli.inspect_container(self._name(config, role), check=False)
        if not result.ok:
            return None
        values = json.loads(result.stdout)
        if not isinstance(values, list) or len(values) != 1:
            raise ValueError("Expected one owned service container")
        self._owned(values[0], config, container=True)
        return values[0]

    def _values(self):
        values = json.loads(read_bytes(self.directory, "secrets.json", limit=16 * 1024))
        if (
            not isinstance(values, dict)
            or set(values) != SECRET_FIELDS
            or any(
                not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z0-9-]{16,128}", v)
                for v in values.values()
            )
        ):
            raise ValueError("Invalid private service secrets")
        return values

    def _files(self, config):
        values = self._values()
        for role, fields in environment(config, values).items():
            atomic_bytes(
                self.directory / f"{role}.env",
                "".join(f"{key}={value}\n" for key, value in fields.items()).encode(),
            )
        atomic_bytes(
            self.directory / "redis.conf",
            (
                f"bind 0.0.0.0\nport 6379\nrequirepass {values['redis']}\nappendonly yes\n"
                "maxmemory 67108864\nmaxmemory-policy noeviction\ndir /data\n"
            ).encode(),
        )

        atomic_bytes(
            self.directory / "clickhouse-client.xml",
            (
                "<config><host>127.0.0.1</host><user>clickhouse</user>"
                f"<password>{values['clickhouse']}</password></config>"
            ).encode(),
        )

    def start(self, *, pull=False):
        config = self.config()
        with FileLease.acquire(self.directory / "operation.lock"):
            if (self.directory / "restore.json").exists():
                progress = json.loads(read_bytes(self.directory, "restore.json", limit=64 * 1024))
                if progress.get("state") != "completed":
                    raise ValueError("Restore is incomplete; recover to a new empty destination")
            if not self.cli.rootless():
                raise ValueError("This service profile requires rootless Podman")
            for image in config["image_lock"]["images"].values():
                if not self.cli.image_exists(image):
                    if not pull:
                        raise ValueError(
                            "Pinned engine images are missing; explicitly admit image pulling"
                        )
                    self.cli.pull(image, timeout=900)
            expected = environment(config, self._values())
            for role in ROLES:
                retained = self._container(config, role)
                if retained is None:
                    continue
                image = json.loads(self.cli.inspect(config["image_lock"]["images"][role]).stdout)[0]
                actual_env = dict(
                    value.split("=", 1)
                    for value in retained.get("Config", {}).get("Env", [])
                    if "=" in value
                )
                if retained.get("Image") != image["Id"] or any(
                    actual_env.get(key) != value for key, value in expected[role].items()
                ):
                    raise ValueError(
                        "Existing service image/configuration changed; "
                        "use explicit upgrade recovery"
                    )
            self._files(config)
            labels = {LABEL: config["id"]}
            pod_name = self._name(config, "pod")
            pod = self.cli.inspect_pod(pod_name, check=False)
            if pod.ok:
                data = json.loads(pod.stdout)
                self._owned(data[0] if isinstance(data, list) else data, config)
            else:
                self.cli.create_pod(
                    pod_name,
                    labels=labels,
                    ports=[
                        f"127.0.0.1:{config['ports']['web']}:3000",
                        f"127.0.0.1:{config['ports']['media']}:9002",
                    ],
                )
            for role in VOLUMES:
                name = self._name(config, role + "-data")
                volume = self.cli.inspect_volume(name, check=False)
                if volume.ok:
                    self._owned(json.loads(volume.stdout)[0], config)
                else:
                    self.cli.create_volume(name, labels=labels)
            for role in (*VOLUMES, "web", "worker"):
                if role == "web":
                    self._wait_services(config, tuple(VOLUMES), seconds=90)
                elif role == "worker":
                    self._wait_services(config, ("web",), seconds=300)
                retained = self._container(config, role)
                if retained is not None:
                    if not retained.get("State", {}).get("Running"):
                        self.cli.start(retained["Id"])
                    continue
                mounts = []
                if role in VOLUMES:
                    mounts.append(f"{self._name(config, role + '-data')}:{VOLUMES[role]}")
                if role == "redis":
                    mounts.append(f"{self.directory / 'redis.conf'}:/run/profile/redis.conf:ro")
                if role == "clickhouse":
                    mounts.append(
                        f"{self.directory / 'clickhouse-client.xml'}"
                        ":/run/profile/clickhouse-client.xml:ro"
                    )
                self.cli.run(
                    config["image_lock"]["images"][role],
                    detach=True,
                    name=self._name(config, role),
                    volumes=mounts,
                    **process(role),
                    extra_args=[
                        "--pod",
                        pod_name,
                        "--http-proxy=false",
                        "--env-file",
                        str(self.directory / f"{role}.env"),
                        "--label",
                        f"{LABEL}={config['id']}",
                        "--security-opt",
                        "no-new-privileges",
                        "--memory",
                        str(
                            (
                                4096
                                if role == "web"
                                else 2048
                                if role in {"worker", "clickhouse"}
                                else 512
                            )
                            * MIB
                        ),
                    ],
                )
            self._wait_services(config, ("worker",), seconds=180)
            atomic_json(
                self.directory / "runtime.json",
                {
                    "schema": "alphacore.engine-runtime.v1",
                    "podman": self.cli.version().stdout.strip(),
                },
            )
        return self.status()

    def backup(self, destination, *, native_bundle=None, native_quiesced=False):
        from alphacore.services._service_snapshot import backup

        return backup(
            self, destination, native_bundle=native_bundle, native_quiesced=native_quiesced
        )

    def restore(self, snapshot, *, target_image_lock=None):
        from alphacore.services._service_snapshot import restore

        return restore(self, snapshot, target_image_lock=target_image_lock)

    def stop(self):
        config = self.config()
        with FileLease.acquire(self.directory / "operation.lock"):
            for role in ("web", "worker", "clickhouse", "postgres", "minio", "redis"):
                container = self._container(config, role)
                if container is not None and container.get("State", {}).get("Running"):
                    self.cli.stop(container["Id"], stop_timeout=60, timeout=85, check=True)
            pod = self.cli.inspect_pod(self._name(config, "pod"), check=False)
            if pod.ok:
                data = json.loads(pod.stdout)
                self._owned(data[0] if isinstance(data, list) else data, config)
                self.cli.stop_pod(self._name(config, "pod"))
        return self.status()

    def _services(self, config, roles=ROLES):
        services = []
        for role in roles:
            row = self._container(config, role)
            services.append(
                {
                    "role": role,
                    "id": row.get("Id") if row else None,
                    "state": row.get("State", {}).get("Status", "unknown") if row else "absent",
                    "running": bool(row and row.get("State", {}).get("Running")),
                    "image": config["image_lock"]["images"][role],
                }
            )
        return services

    def _wait_services(self, config, roles, *, seconds):
        deadline = time.monotonic() + seconds
        while True:
            services = self._services(config, roles)
            if not all(service["running"] for service in services):
                raise RuntimeError("An engine dependency exited; inspect the owned service logs")
            if all(readiness(self.cli, services, config).values()):
                return
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "Engine dependencies did not become ready before the startup deadline"
                )
            time.sleep(1)

    def status(self):
        config = self.config()
        services = self._services(config)
        checks = readiness(self.cli, services, config)
        return {
            "schema": "alphacore.langfuse-status.v1",
            "id": config["id"],
            "release": config["image_lock"]["release"],
            "services": services,
            "ready": all(checks.values()),
            "health": checks,
            "ports": config["ports"],
            "autostart": False,
            "features": {
                key: "disabled"
                for key in ("models", "gateway", "halo", "smtp", "enterprise", "telemetry")
            },
            "native_offline": "independent",
        }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--image-lock", type=Path, help="Override the packaged tested image lock")
    init.add_argument("--web-port", type=int, default=19300)
    init.add_argument("--media-port", type=int, default=19090)
    start = sub.add_parser("start")
    start.add_argument("--pull", action="store_true")
    sub.add_parser("stop")
    sub.add_parser("doctor")
    save = sub.add_parser("backup")
    save.add_argument("--output", required=True, type=Path)
    save.add_argument("--native-bundle", type=Path)
    save.add_argument("--native-quiesced", action="store_true")
    recover = sub.add_parser("restore")
    recover.add_argument("--snapshot", required=True, type=Path)
    upgrade = sub.add_parser(
        "upgrade", help="Stage 4.76→4.77 in new volumes; explicit start follows"
    )
    upgrade.add_argument("--snapshot", required=True, type=Path)
    args = parser.parse_args(argv)
    profile = LangfuseProfile(args.directory)
    if args.command == "init":
        result = profile.initialize(
            json.loads(args.image_lock.read_text()) if args.image_lock else None,
            web_port=args.web_port,
            media_port=args.media_port,
        )
    elif args.command == "start":
        result = profile.start(pull=args.pull)
    elif args.command == "stop":
        result = profile.stop()
    elif args.command == "backup":
        native = (
            read_bytes(
                args.native_bundle.absolute().parent,
                args.native_bundle.name,
                limit=64 * 1024 * 1024,
            )
            if args.native_bundle
            else None
        )
        result = profile.backup(
            args.output, native_bundle=native, native_quiesced=args.native_quiesced
        )
    elif args.command == "restore":
        result = profile.restore(args.snapshot)
    elif args.command == "upgrade":
        lock = json.loads(files("alphacore.services").joinpath("langfuse-images.json").read_text())
        result = profile.restore(args.snapshot, target_image_lock=lock)
    else:
        result = profile.status()
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
