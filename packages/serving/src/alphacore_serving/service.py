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

from .autoscale import IdleGpuScaler, ScalerSettings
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


async def watch_credentials(
    path: Path, credentials: dict[str, str], pool: Pool, tenant: Tenant, interval: float = 5
):
    """Apply edits to the credentials file in place; keep the old keys if it is invalid."""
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
        for name in set(loaded.values()):
            pool.add_tenant(name, tenant)
        credentials.clear()
        credentials.update(loaded)
        logging.getLogger(__name__).info(
            "credentials reloaded: %d keys, %d tenants", len(loaded), len(set(loaded.values()))
        )


async def serve(config: ServiceConfig):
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
        tasks = [
            EndpointMonitor(controller, client, config.endpoints, config.monitor).run(),
            watch_credentials(config.credentials_path, config.credentials, pool, config.tenant),
        ]
        if config.autoscale is not None:
            urls = {endpoint.name: endpoint.url for endpoint in config.endpoints}
            tasks.append(IdleGpuScaler(config.autoscale, urls).run())
        background = asyncio.gather(*tasks)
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
            background.cancel()
            await asyncio.gather(background, return_exceptions=True)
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
    asyncio.run(serve(load_config(args.config)))
