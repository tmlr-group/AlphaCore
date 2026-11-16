"""Run the gateway over operator-managed engines from one JSON configuration."""

import argparse
import asyncio
import ctypes
import json
import logging
import os
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn

from .autoscale import IdleGpuScaler, ScalerSettings, slot_ports
from .control import Controller
from .gateway import GatewayLimits, create_app
from .monitor import EndpointMonitor, EndpointSpec, MonitorSettings
from .pool import ModelIdentity, Pool, Tenant


@dataclass(frozen=True)
class ServiceConfig:
    host: str
    port: int
    credentials_path: Path
    models: dict[str, ModelIdentity]
    endpoints: list[EndpointSpec]
    credentials: dict[str, str]
    upstream_key: str | None
    tenant: Tenant
    max_queued: int
    affinity_slack: int
    limits: GatewayLimits
    monitor: MonitorSettings
    autoscale: ScalerSettings | None = None


def _read_private(path: Path) -> str:
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError(f"{path} must be readable by its owner only (mode 0600)")
    return path.read_text()


def _load_credentials(path: Path) -> dict[str, str]:
    credentials = json.loads(_read_private(path))
    if (
        not isinstance(credentials, dict)
        or not credentials
        or not all(
            isinstance(key, str) and key and isinstance(tenant, str) and tenant
            for key, tenant in credentials.items()
        )
    ):
        raise ValueError("credentials must map nonempty bearer keys to tenant names")
    return credentials


def load_config(path: Path) -> ServiceConfig:
    """Secrets live in separate owner-only files named relative to the configuration."""
    path = Path(path)
    raw = json.loads(path.read_text())
    models = {logical: ModelIdentity(**identity) for logical, identity in raw["models"].items()}
    endpoints = [
        EndpointSpec(item["name"], item["url"], models[item["model"]], item.get("capacity", 1))
        for item in raw["replicas"]
    ]
    credentials_path = path.parent / raw["credentials"]
    credentials = _load_credentials(credentials_path)
    upstream_key = None
    if "upstream_key" in raw:
        upstream_key = _read_private(path.parent / raw["upstream_key"]).strip()
    pool = raw.get("pool", {})
    autoscale = None
    if "autoscale" in raw:
        options = dict(raw["autoscale"])
        options["slots"] = tuple(options["slots"])
        options["launch"] = tuple(options["launch"])
        options["exclude_gpus"] = tuple(options.get("exclude_gpus", ()))
        autoscale = ScalerSettings(**options)
        slot_ports(autoscale, {endpoint.name: endpoint.url for endpoint in endpoints})
    if pool.get("max_queued", 64) < 1 or pool.get("affinity_slack", 8) < 0:
        raise ValueError("pool max_queued must be positive and affinity_slack nonnegative")
    return ServiceConfig(
        host=raw.get("host", "127.0.0.1"),
        port=raw["port"],
        credentials_path=credentials_path,
        models=models,
        endpoints=endpoints,
        credentials=credentials,
        upstream_key=upstream_key or None,
        tenant=Tenant(**raw.get("tenant", {})),
        max_queued=pool.get("max_queued", 64),
        affinity_slack=pool.get("affinity_slack", 8),
        # The service always runs a monitor, so refused replicas can be drained at once.
        limits=GatewayLimits(**{"drain_on_connect_error": True, **raw.get("limits", {})}),
        monitor=MonitorSettings(**raw.get("monitor", {})),
        autoscale=autoscale,
    )


def _apply_credentials(credentials: dict[str, str], loaded: dict[str, str], pool: Pool, tenant):
    for name in set(loaded.values()):
        pool.add_tenant(name, tenant)
    credentials.clear()
    credentials.update(loaded)


async def watch_credentials(
    path: Path, credentials: dict[str, str], pool: Pool, tenant, interval: float = 5
):
    """Apply edits to the credentials file in place; keep the old keys if it is invalid.

    `tenant` is the limits for new tenants, or a callable returning the current ones.
    """
    seen = path.stat().st_mtime_ns
    while True:
        await asyncio.sleep(interval)
        try:
            changed = path.stat().st_mtime_ns
            if changed == seen:
                continue
            seen = changed
            loaded = _load_credentials(path)
        except (OSError, ValueError) as error:
            logging.getLogger(__name__).warning("credentials not reloaded: %r", error)
            continue
        _apply_credentials(credentials, loaded, pool, tenant() if callable(tenant) else tenant)
        logging.getLogger(__name__).info(
            "credentials reloaded: %d keys, %d tenants", len(loaded), len(set(loaded.values()))
        )


async def watch_config(path: Path, apply, interval: float = 5):
    """Reload the configuration when its file changes; keep the running one if invalid."""
    seen = path.stat().st_mtime_ns
    while True:
        await asyncio.sleep(interval)
        try:
            changed = path.stat().st_mtime_ns
            if changed == seen:
                continue
            seen = changed
            config = load_config(path)
        except (OSError, ValueError, KeyError, TypeError) as error:
            logging.getLogger(__name__).warning("configuration not reloaded: %r", error)
            continue
        apply(config)


async def serve(config: ServiceConfig, config_path: Path | None = None, reload_seconds: float = 5):
    """Run the gateway; with `config_path`, apply edits to that file while running."""
    headers = {"authorization": f"Bearer {config.upstream_key}"} if config.upstream_key else {}
    # No client read timeout: the gateway's request deadline bounds each request and
    # the monitor sets its own probe timeout. Never route engine traffic via proxies.
    async with httpx.AsyncClient(
        headers=headers,
        trust_env=False,
        timeout=httpx.Timeout(10, read=None),
        limits=httpx.Limits(max_connections=None, max_keepalive_connections=64),
    ) as client:
        # Every key holder gets the same tenant limits; there is no per-user quota.
        tenants = {tenant: config.tenant for tenant in set(config.credentials.values())}
        pool = Pool(tenants, max_queued=config.max_queued, affinity_slack=config.affinity_slack)
        controller = Controller(pool, client)
        app = create_app(pool, config.models, config.credentials, client, limits=config.limits)
        monitor = EndpointMonitor(controller, client, config.endpoints, config.monitor)
        live = {"config": config, "scaler": None, "scaler_task": None}
        credentials = config.credentials
        background = [
            asyncio.create_task(monitor.run()),
            asyncio.create_task(
                watch_credentials(
                    config.credentials_path, credentials, pool, lambda: live["config"].tenant
                )
            ),
        ]

        def set_scaler(settings, endpoints):
            urls = {endpoint.name: endpoint.url for endpoint in endpoints}
            if settings is None:
                if live["scaler_task"] is not None:
                    live["scaler_task"].cancel()
                live["scaler"] = live["scaler_task"] = None
            elif live["scaler"] is None:
                live["scaler"] = IdleGpuScaler(settings, urls)
                live["scaler_task"] = asyncio.create_task(live["scaler"].run())
            else:
                live["scaler"].update(settings, urls)

        def apply(new: ServiceConfig):
            old = live["config"]
            log = logging.getLogger(__name__)
            if (new.host, new.port, new.credentials_path) != (
                old.host,
                old.port,
                old.credentials_path,
            ):
                log.warning("listen address and credentials path changes need a restart")
            app.state.models = dict(new.models)
            app.state.limits = new.limits
            for name in pool.tenants:
                pool.tenants[name] = new.tenant
            pool.max_queued = new.max_queued
            pool.affinity_slack = new.affinity_slack
            if new.upstream_key != old.upstream_key:
                client.headers.pop("authorization", None)
                if new.upstream_key:
                    client.headers["authorization"] = f"Bearer {new.upstream_key}"
            _apply_credentials(credentials, new.credentials, pool, new.tenant)
            monitor.update(new.endpoints, new.monitor)
            set_scaler(new.autoscale, new.endpoints)
            live["config"] = new
            log.info(
                "configuration reloaded: %d replicas, %d keys",
                len(new.endpoints),
                len(new.credentials),
            )

        set_scaler(config.autoscale, config.endpoints)
        if config_path is not None:
            background.append(
                asyncio.create_task(watch_config(Path(config_path), apply, reload_seconds))
            )
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host=config.host,
                port=config.port,
                lifespan="off",
                # The gateway logs its own per-request line with tenant and replica.
                access_log=False,
                timeout_graceful_shutdown=config.monitor.drain_seconds,
            )
        )
        try:
            await server.serve()
        finally:
            tasks = [*background, *filter(None, [live["scaler_task"]])]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await controller.reconcile(desired=set(), timeout=config.monitor.drain_seconds)


def _return_large_buffers_to_os():
    """Keep RSS bounded after multi-megabyte request bodies on glibc.

    glibc raises its mmap threshold after the first large free, after which large
    body buffers come from the heap and stay resident once freed. A fixed 1 MiB
    threshold (M_MMAP_THRESHOLD) maps such buffers individually and unmaps them on
    free. Other C libraries keep their default behavior.
    """
    try:
        ctypes.CDLL("libc.so.6").mallopt(-3, 1024 * 1024)
    except (OSError, AttributeError):
        pass


def add_key(path: Path, tenant: str) -> str:
    """Append a new random bearer key for a tenant to an owner-only credentials file.

    The key ends with `-<tenant>` so holders and operators can tell keys apart; the
    256-bit random part is the secret.
    """
    path = Path(path)
    credentials = json.loads(_read_private(path)) if path.exists() else {}
    key = f"sk-{secrets.token_urlsafe(32)}-{tenant}"
    credentials[key] = tenant
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        json.dump(credentials, file, indent=2)
        file.write("\n")
    os.replace(temporary, path)
    return key


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m alphacore_serving")
    commands = parser.add_subparsers(dest="command", required=True)
    serve_command = commands.add_parser("serve", help="run the gateway and endpoint monitor")
    serve_command.add_argument("--config", type=Path, required=True)
    key_command = commands.add_parser("add-key", help="create a bearer key for a tenant")
    key_command.add_argument("--credentials", type=Path, required=True)
    key_command.add_argument("--tenant", required=True)
    args = parser.parse_args(argv)
    if args.command == "add-key":
        print(add_key(args.credentials, args.tenant))
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # httpx logs every request at INFO, including each monitor probe.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    _return_large_buffers_to_os()
    asyncio.run(serve(load_config(args.config), args.config))
