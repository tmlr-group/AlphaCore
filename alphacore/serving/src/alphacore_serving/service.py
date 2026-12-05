"""Run the gateway over operator-managed engines from one JSON configuration."""

import argparse
import asyncio
import ctypes
import json
import logging
import os
import secrets
import socket
import stat
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
import uvicorn

from .autoscale import IdleGpuScaler, ScalerSettings, slot_ports
from .control import Controller
from .gateway import GatewayLimits, create_app
from .hoststatus import GpuSampler, HostStatus, StatusSettings
from .monitor import EndpointMonitor, EndpointSpec, MonitorSettings
from .pool import ModelIdentity, Pool, Tenant
from .unixsocket import validate_socket_path
from .useractions import ActionServer, ActionSettings

# A new gateway process waits this long at most for its first probe of every replica.
WARMUP_SECONDS = 30.0
ACCEPT_GRACE_SECONDS = 1.0
# How often a gateway process writes its per-tenant request counts.
USAGE_SAVE_SECONDS = 60.0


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
    # How long a stopping gateway keeps serving its open requests.
    shutdown_seconds: float = 30.0
    # Replicas that take no new requests and leave once their open requests end, each
    # with the operator's note ({"reason", "by", "since"}; empty when not given).
    draining: dict[str, dict] = field(default_factory=dict)
    # Tenants whose /status also lists every tenant's running and queued requests.
    admin_tenants: frozenset[str] = frozenset()
    # Operator notes for reserved GPUs (autoscale `exclude_gpus`), by GPU index.
    reservations: dict[int, dict] = field(default_factory=dict)
    # Serves /pool/status when set.
    status: StatusSettings | None = None
    # GPUs held for a user by index: a note with "user" and, once it runs, "until"
    # (ISO time). The scaler never claims a GPU while its hold lasts.
    holds: dict[int, dict] = field(default_factory=dict)
    # Local users' actions (asking for GPUs) over a Unix socket, when set.
    actions: ActionSettings | None = None

    def hold_ends(self) -> dict[int, float | None]:
        """Wall-clock end of each hold; None while it has none yet."""
        ends = {}
        for index, hold in self.holds.items():
            until = hold.get("until")
            ends[index] = datetime.fromisoformat(until).timestamp() if until else None
        return ends

    def routable(self) -> list[EndpointSpec]:
        return [endpoint for endpoint in self.endpoints if endpoint.name not in self.draining]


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


def _note(value) -> dict:
    """An operator note: a dict of strings, or `true` for a note without details."""
    if value is True:
        return {}
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and isinstance(text, str) for key, text in value.items()
    ):
        raise ValueError("a note must be true or an object of strings")
    return dict(value)


def _hold(value) -> dict:
    """A GPU hold: the holder's "user" plus text or number details."""
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("user"), str)
        or not all(
            isinstance(key, str) and isinstance(item, (str, int, float))
            for key, item in value.items()
        )
    ):
        raise ValueError("a hold must name its user and hold only text or numbers")
    return dict(value)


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
        options["gpu_domains"] = tuple(map(tuple, options.get("gpu_domains", ())))
        autoscale = ScalerSettings(**options)
        slot_ports(autoscale, {endpoint.name: endpoint.url for endpoint in endpoints})
    actions = None
    if "actions" in raw:
        options = dict(raw["actions"])
        options["command"] = tuple(options["command"])
        actions = ActionSettings(**options)
    status = None
    if "status" in raw:
        options = dict(raw["status"])
        options["hosts"] = tuple((host["name"], host.get("url")) for host in options["hosts"])
        status = StatusSettings(**options)
    if pool.get("max_queued", 64) < 1 or pool.get("affinity_slack", 8) < 0:
        raise ValueError("pool max_queued must be positive and affinity_slack nonnegative")
    if raw.get("shutdown_seconds", 30) < 0:
        raise ValueError("shutdown_seconds must be nonnegative")
    config = ServiceConfig(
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
        shutdown_seconds=raw.get("shutdown_seconds", 30.0),
        draining={
            item["name"]: _note(item["draining"])
            for item in raw["replicas"]
            if item.get("draining")
        },
        admin_tenants=frozenset(raw.get("admin_tenants", ())),
        reservations={
            int(index): _note(note) for index, note in raw.get("reservations", {}).items()
        },
        status=status,
        holds={int(index): _hold(hold) for index, hold in raw.get("holds", {}).items()},
        actions=actions,
    )
    config.hold_ends()  # Reject an unreadable "until" now rather than in the scaler.
    return config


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


def _address(host: str, port: int):
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0]


def _bind(host: str, port: int) -> socket.socket:
    family, kind, protocol, _, address = _address(host, port)
    listener = socket.socket(family, kind, protocol)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(address)
    except OSError:
        listener.close()
        raise
    return listener


def _take_listener(path: Path | None, host: str, port: int):
    """Return the listening socket and the connection to the gateway it came from.

    A gateway already running from the same configuration hands over its listening
    socket through the Unix socket at `path`. Both processes then accept from one
    socket, so no connection waiting to be accepted is lost when the old one stops.
    """
    predecessor = None
    if path is not None:
        validate_socket_path(path)
        predecessor = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        predecessor.settimeout(5)
        try:
            predecessor.connect(str(path))
            _, descriptors, _, _ = socket.recv_fds(predecessor, 16, 1)
        except OSError:
            descriptors = []
        if not descriptors:
            predecessor.close()
            predecessor = None
        else:
            listener = socket.socket(fileno=descriptors[0])
            if listener.getsockname()[:2] == _address(host, port)[4][:2]:
                return listener, predecessor
            listener.close()  # The address changed: the old gateway still retires.
    return _bind(host, port), predecessor


def _handoff_socket(path: Path) -> socket.socket:
    """Listen at `path` for the next gateway process; only this user may connect."""
    validate_socket_path(path)
    path.unlink(missing_ok=True)
    handoff = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    umask = os.umask(0o177)
    try:
        handoff.bind(str(path))
    finally:
        os.umask(umask)
    handoff.listen()
    handoff.setblocking(False)
    return handoff


async def _offer_listener(handoff: socket.socket, listener: socket.socket, retire):
    """Give `listener` to each successor that connects; `retire` once one is serving."""
    loop = asyncio.get_running_loop()
    with handoff:
        while True:
            successor, _ = await loop.sock_accept(handoff)
            with successor:
                socket.send_fds(successor, [b"listener"], [listener.fileno()])
                if await loop.sock_recv(successor, 16) == b"serving":
                    retire()
                    return


class _Server(uvicorn.Server):
    """Runs `on_started` once accepting and `on_shutdown` before open requests drain."""

    def __init__(self, config: uvicorn.Config, on_started, on_shutdown):
        super().__init__(config)
        self._on_started = on_started
        self._on_shutdown = on_shutdown

    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            self._on_started()

    async def shutdown(self, sockets=None):
        self._on_shutdown()
        # Stop accepting first; a connection accepted just before has a moment to
        # send its request before uvicorn closes idle connections.
        for server in self.servers:
            server.close()
        await asyncio.sleep(ACCEPT_GRACE_SECONDS)
        await super().shutdown(sockets)


async def serve(config: ServiceConfig, config_path: Path | None = None, reload_seconds: float = 5):
    """Run the gateway; with `config_path`, apply edits to that file while running.

    Starting a second process from the same configuration file replaces this one
    without refusing a request: the new process takes over the listening socket,
    warms up, starts accepting, and this one then finishes its open requests (up to
    `shutdown_seconds`) and exits.
    """
    handoff_path = None
    if config_path is not None:
        handoff_path = Path(config_path).parent / f".gateway-{config.port}.handoff"
    # Take or bind the port first so a port held by another program fails at once.
    listener, predecessor = await asyncio.to_thread(
        _take_listener, handoff_path, config.host, config.port
    )
    headers = {"authorization": f"Bearer {config.upstream_key}"} if config.upstream_key else {}
    # No client read timeout: the gateway's request deadline bounds each request and
    # the monitor sets its own probe timeout. Never route engine traffic via proxies.
    async with (
        httpx.AsyncClient(
            headers=headers,
            trust_env=False,
            timeout=httpx.Timeout(10, read=None),
            limits=httpx.Limits(max_connections=None, max_keepalive_connections=64),
        ) as client,
        httpx.AsyncClient(trust_env=False) as peers,
    ):
        # Every key holder gets the same tenant limits; there is no per-user quota.
        tenants = {tenant: config.tenant for tenant in set(config.credentials.values())}
        pool = Pool(tenants, max_queued=config.max_queued, affinity_slack=config.affinity_slack)
        controller = Controller(pool, client)
        app = create_app(
            pool,
            config.models,
            config.credentials,
            client,
            limits=config.limits,
            admin_tenants=config.admin_tenants,
        )
        monitor = EndpointMonitor(controller, client, config.routable(), config.monitor)
        live = {
            "config": config,
            "scaler": None,
            "scaler_task": None,
            "server": None,
            "status": None,
            "sampler_task": None,
            "actions": None,
            "actions_task": None,
            "accepting": False,
        }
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
            if live["scaler"] is not None:
                live["scaler"].holds = live["config"].hold_ends()

        async def pool_status(scope):
            host = live["status"]
            local = await host.local(live["config"], pool, live["scaler"], app.state.usage)
            return local if scope == "local" else await host.pool(local)

        def set_status(settings):
            if settings is None:
                if live["sampler_task"] is not None:
                    live["sampler_task"].cancel()
                live["status"] = live["sampler_task"] = app.state.pool_status = None
                return
            if live["status"] is None:
                sampler = GpuSampler(settings.interval_seconds, settings.window_seconds)
                live["status"] = HostStatus(settings, client, peers, sampler)
                live["sampler_task"] = asyncio.create_task(sampler.run())
            host = live["status"]
            host.settings = settings
            app.state.usage.directory = settings.usage_dir
            host.sampler.interval = settings.interval_seconds
            host.sampler.window = settings.window_seconds
            app.state.pool_status = pool_status

        actions_lock = asyncio.Lock()

        async def set_actions(settings):
            async with actions_lock:
                await _set_actions(settings)

        def start_actions(settings):
            # Only a gateway that has taken over the port serves the socket: a successor
            # that fails before that leaves the running gateway's socket alone.
            if live["accepting"]:
                live["actions_task"] = asyncio.create_task(set_actions(settings))

        async def _set_actions(settings):
            server = live["actions"]
            if server is not None and (
                settings is None or settings.socket != server.settings.socket
            ):
                await server.close()
                live["actions"] = server = None
            if settings is None:
                return
            if server is not None:
                server.settings = settings
                return
            server = ActionServer(settings)
            try:
                await server.start()
            except OSError as error:
                logging.getLogger(__name__).warning("user actions unavailable: %r", error)
                return
            live["actions"] = server

        def apply(new: ServiceConfig):
            old = live["config"]
            log = logging.getLogger(__name__)
            if (new.host, new.port, new.credentials_path) != (
                old.host,
                old.port,
                old.credentials_path,
            ):
                log.warning(
                    "listen address and credentials path changes apply to a new gateway process"
                )
            app.state.models = dict(new.models)
            app.state.limits = new.limits
            app.state.admin_tenants = new.admin_tenants
            for name in pool.tenants:
                pool.tenants[name] = new.tenant
            pool.max_queued = new.max_queued
            pool.affinity_slack = new.affinity_slack
            if new.upstream_key != old.upstream_key:
                client.headers.pop("authorization", None)
                if new.upstream_key:
                    client.headers["authorization"] = f"Bearer {new.upstream_key}"
            _apply_credentials(credentials, new.credentials, pool, new.tenant)
            monitor.update(new.routable(), new.monitor)
            live["config"] = new
            set_scaler(new.autoscale, new.endpoints)
            set_status(new.status)
            if new.actions != old.actions:
                start_actions(new.actions)
            if live["server"] is not None:
                live["server"].config.timeout_graceful_shutdown = new.shutdown_seconds
            log.info(
                "configuration reloaded: %d replicas, %d keys",
                len(new.endpoints),
                len(new.credentials),
            )

        set_scaler(config.autoscale, config.endpoints)
        set_status(config.status)

        async def save_usage():
            while True:
                await asyncio.sleep(USAGE_SAVE_SECONDS)
                try:
                    # On the event loop, where requests change the counts; a small file.
                    app.state.usage.save()
                except OSError as error:
                    logging.getLogger(__name__).warning("usage not saved: %r", error)

        background.append(asyncio.create_task(save_usage()))
        reload_task = None
        if config_path is not None:
            reload_task = asyncio.create_task(
                watch_config(Path(config_path), apply, reload_seconds)
            )
            background.append(reload_task)

        log = logging.getLogger(__name__)
        offer = None

        def retire():
            log.info("a new gateway process took over; finishing open requests")
            server.should_exit = True

        def started():
            nonlocal offer, predecessor
            if handoff_path is not None:
                try:
                    handoff = _handoff_socket(handoff_path)
                except OSError as error:
                    log.warning("no handover to a later gateway process: %r", error)
                else:
                    offer = asyncio.create_task(_offer_listener(handoff, listener, retire))
                    background.append(offer)
            if predecessor is not None:
                with predecessor:
                    predecessor.sendall(b"serving")
                predecessor = None
            live["accepting"] = True
            start_actions(live["config"].actions)
            log.info("accepting on %s:%d", config.host, config.port)

        def stop_changes():
            # A stopping gateway only finishes open requests: a successor may already
            # be launching replicas and applying configuration edits.
            for task in (reload_task, live["scaler_task"], live["sampler_task"], offer):
                if task is not None:
                    task.cancel()

        server = _Server(
            uvicorn.Config(
                app,
                host=config.host,
                port=config.port,
                lifespan="off",
                # The gateway logs its own per-request line with tenant and replica.
                access_log=False,
                timeout_graceful_shutdown=config.shutdown_seconds,
            ),
            on_started=started,
            on_shutdown=stop_changes,
        )
        live["server"] = server
        try:
            await monitor.wait_probed(WARMUP_SECONDS)
            await server.serve(sockets=[listener])
        finally:
            listener.close()
            if predecessor is not None:
                predecessor.close()  # Startup failed: the old gateway keeps serving.
            owned = [live["scaler_task"], live["sampler_task"], live["actions_task"]]
            tasks = [*background, *filter(None, owned)]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if live["actions"] is not None:
                await live["actions"].close()
            try:
                app.state.usage.save()
            except OSError as error:
                logging.getLogger(__name__).warning("usage not saved: %r", error)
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
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(process)d %(levelname)s %(name)s %(message)s"
    )
    # httpx logs every request at INFO, including each monitor probe.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    _return_large_buffers_to_os()
    asyncio.run(serve(load_config(args.config), args.config))
