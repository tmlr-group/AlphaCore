"""Per-host GPU and replica report behind the optional, unauthenticated `/pool/status`.

Each gateway samples its own host's GPUs with nvidia-smi and attributes every GPU
process to a Linux user and, when one of its ancestors was started with `--port N`
for a configured replica port (as `vllm serve` is), to that replica. A gateway asked
for the whole pool combines its own report with the local reports of its peers.
"""

import asyncio
import logging
import math
import subprocess
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import psutil

from .gpumemory import gpu_rows, read_driver_memory, smi_query
from .monitor import engine_gauges
from .usage import WINDOW_SECONDS

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StatusSettings:
    # This host's name, as listed in `hosts`.
    name: str
    # Every host in display order: (name, base URL of its gateway), None for this host.
    hosts: tuple[tuple[str, str | None], ...]
    interval_seconds: float = 2.0
    window_seconds: float = 10.0
    peer_seconds: float = 3.0
    # Where gateway processes keep per-tenant request counts across handovers.
    usage_dir: str | None = None

    def __post_init__(self):
        seconds = (self.interval_seconds, self.window_seconds, self.peer_seconds)
        if not all(math.isfinite(value) and value > 0 for value in seconds):
            raise ValueError("status durations must be positive and finite")
        names = [name for name, _ in self.hosts]
        if len(set(names)) != len(names) or self.name not in names:
            raise ValueError("status hosts must be unique and include this host")
        if any((url is None) != (name == self.name) for name, url in self.hosts):
            raise ValueError("every status host except this one needs a gateway URL")


# Seconds between warnings about a failing `nvidia-smi -q -d MEMORY` in the status path.
DRIVER_WARNING_SECONDS = 600.0
_driver_warned_at = -math.inf


def driver_memory_or_empty(read=read_driver_memory, clock=time.monotonic):
    """The driver memory report, or {} (the CSV figures alone) when it fails, so the
    status keeps showing current GPUs; the failure is logged at most every
    DRIVER_WARNING_SECONDS. The scaler does not use this and fails closed instead."""
    global _driver_warned_at
    try:
        return read()
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        now = clock()
        if now - _driver_warned_at >= DRIVER_WARNING_SECONDS:
            _driver_warned_at = now
            log.warning("GPU memory report failed; showing memory.used only: %r", error)
        return {}


def read_gpu_sample():
    """(GPU rows, compute process rows) from nvidia-smi, including other users' processes.

    Memory in use includes driver-held memory that no process owns (see `gpumemory`)."""
    gpus = [
        {
            "index": int(row["index"]),
            "uuid": row["uuid"],
            "util": int(row["utilization.gpu"]) if row["utilization.gpu"].isdigit() else None,
            "memory_used_mib": row["memory_used_mib"],
            "memory_total_mib": int(row["memory.total"]),
        }
        for row in gpu_rows(
            "index", "uuid", "utilization.gpu", "memory.total", driver=driver_memory_or_empty
        )
    ]
    processes = [
        {"gpu_uuid": uuid, "pid": int(pid), "memory_mib": int(used) if used.isdigit() else 0}
        for uuid, pid, used in smi_query("--query-compute-apps=gpu_uuid,pid,used_memory")
    ]
    return gpus, processes


def _port_argument(arguments: list[str]) -> int | None:
    for position, argument in enumerate(arguments):
        if argument == "--port" and position + 1 < len(arguments):
            value = arguments[position + 1]
        elif argument.startswith("--port="):
            value = argument[len("--port=") :]
        else:
            continue
        return int(value) if value.isdigit() else None
    return None


def process_owner(pid: int) -> tuple[str, int | None]:
    """The process's user and the `--port` of the nearest ancestor (or itself) that has one."""
    process = psutil.Process(pid)
    user = process.username()
    for candidate in (process, *process.parents()):
        try:
            port = _port_argument(candidate.cmdline())
        except psutil.Error:
            continue
        if port is not None:
            return user, port
    return user, None


class GpuSampler:
    """Keep the latest GPU inventory and each GPU's utilization over a short window."""

    def __init__(
        self,
        interval: float = 2.0,
        window: float = 10.0,
        *,
        read=read_gpu_sample,
        owner=process_owner,
        clock=time.monotonic,
    ):
        self.interval = interval
        self.window = window
        self._read = read
        self._owner = owner
        self._clock = clock
        self._history: dict[str, deque] = {}
        self._owners: dict[int, tuple[str, int | None]] = {}
        self._gpus: list[dict] = []
        self._processes: list[dict] = []
        self._averages: dict[str, int] = {}

    def sample(self):
        gpus, processes = self._read()
        now = self._clock()
        averages = {}
        for gpu in gpus:
            history = self._history.setdefault(gpu["uuid"], deque())
            if gpu["util"] is not None:
                history.append((now, gpu["util"]))
            while history and now - history[0][0] > self.window:
                history.popleft()
            if history:
                averages[gpu["uuid"]] = round(sum(util for _, util in history) / len(history))
        pids = {process["pid"] for process in processes}
        owners = {pid: owner for pid, owner in self._owners.items() if pid in pids}
        for pid in pids - owners.keys():
            try:
                owners[pid] = self._owner(pid)
            except (psutil.Error, OSError):
                owners[pid] = ("?", None)
        # Replace whole values: gpus() reads them from the event loop meanwhile.
        self._owners = owners  # First: new processes must find their owners.
        self._gpus, self._processes, self._averages = gpus, processes, averages

    def gpus(self) -> list[dict]:
        """Latest GPUs, each with its window average and its processes' user and port."""
        result = []
        gpus, all_processes, averages = self._gpus, self._processes, self._averages
        owners = self._owners
        for gpu in sorted(gpus, key=lambda gpu: gpu["index"]):
            processes = []
            for process in all_processes:
                if process["gpu_uuid"] == gpu["uuid"]:
                    user, port = owners.get(process["pid"], ("?", None))
                    processes.append(
                        {
                            "pid": process["pid"],
                            "user": user,
                            "memory_mib": process["memory_mib"],
                            "port": port,
                        }
                    )
            result.append(
                {
                    **gpu,
                    "util_avg": averages.get(gpu["uuid"]),
                    "processes": processes,
                }
            )
        return result

    async def run(self):
        while True:
            try:
                await asyncio.to_thread(self.sample)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # Keep sampling through transient nvidia-smi failures.
                log.warning("GPU sample failed: %r", error)
            await asyncio.sleep(self.interval)


class HostStatus:
    """Build this host's report and combine it with the peers' reports."""

    def __init__(
        self,
        settings: StatusSettings,
        engines: httpx.AsyncClient,
        peers: httpx.AsyncClient,
        sampler: GpuSampler,
    ):
        # Engine requests carry the upstream key; peer gateways get a client without it.
        self.settings = settings
        self.engines = engines
        self.peers = peers
        self.sampler = sampler
        self._last: dict[str, tuple[dict, float]] = {}

    async def _engine(self, url: str) -> tuple[int | None, int | None]:
        base = url.rstrip("/")
        base = base[: -len("/v1")] if base.endswith("/v1") else base
        try:
            response = await self.engines.get(base + "/metrics", timeout=self.settings.peer_seconds)
            response.raise_for_status()
            return engine_gauges(response.text)
        except (httpx.HTTPError, ValueError):
            return None, None

    async def local(self, config, pool, scaler, usage=None) -> dict:
        """This host's GPUs, the replicas running on them and this gateway's tenants,
        with each tenant's requests and failures over the last day when `usage` is given."""
        names = {urlsplit(endpoint.url).port: endpoint.name for endpoint in config.endpoints}
        urls = {endpoint.name: endpoint.url for endpoint in config.endpoints}
        autoscale = config.autoscale
        gpus = self.sampler.gpus()
        ends, wall = config.hold_ends(), time.time()
        placed: dict[str, set[int]] = {}
        for gpu in gpus:
            for process in gpu["processes"]:
                replica = names.get(process.pop("port"))
                if replica is not None:
                    process["replica"] = replica
                    placed.setdefault(replica, set()).add(gpu["index"])
            if autoscale is not None and gpu["index"] in autoscale.exclude_gpus:
                gpu["reserved"] = config.reservations.get(gpu["index"], {})
            end = ends.get(gpu["index"], 0.0)
            if gpu["index"] in ends and (end is None or end > wall):
                gpu["hold"] = config.holds[gpu["index"]] | {
                    "remaining_seconds": None if end is None else end - wall
                }
            idle = not gpu["processes"] and (
                autoscale is None or gpu["memory_used_mib"] < autoscale.idle_memory_mib
            )
            if idle and scaler is not None and "reserved" not in gpu and "hold" not in gpu:
                idle_for = scaler.idle_for(gpu["uuid"])
                if idle_for is not None:
                    gpu["claim_in_seconds"] = max(0.0, autoscale.idle_seconds - idle_for)
        loads = await asyncio.gather(*(self._engine(urls[name]) for name in placed))
        slots = set(autoscale.slots) if autoscale is not None else set()
        replicas = []
        for (name, indices), (running, waiting) in zip(placed.items(), loads):
            if name in config.draining:
                state = "draining"
            elif name in pool.replicas:
                state = pool.replicas[name].state
            else:
                state = "loading"
            entry = {
                "name": name,
                "gpus": sorted(indices),
                "state": state,
                "kind": "auto" if name in slots else "fixed",
                "running": running,
                "waiting": waiting,
            }
            if name in config.draining:
                entry["note"] = config.draining[name]
            replicas.append(entry)
        tenants = {
            name: counters
            for name, counters in pool.snapshot()["tenants"].items()
            if counters["active"] or counters["queued"]
        }
        report = {
            "host": self.settings.name,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "replicas": sorted(replicas, key=lambda replica: replica["name"]),
            "gpus": gpus,
            "tenants": tenants,
        }
        if usage is not None:
            # On the event loop: record() changes the counts there; the files are small.
            report["usage"] = usage.totals()
            report["usage_window_seconds"] = WINDOW_SECONDS
        if config.actions is not None:
            report["actions"] = {
                "socket": config.actions.socket,
                "default_minutes": config.actions.default_minutes,
                "max_minutes": config.actions.max_minutes,
            }
        return report

    async def _peer(self, name: str, url: str) -> dict:
        try:
            response = await self.peers.get(
                url.rstrip("/") + "/pool/status",
                params={"scope": "local"},
                timeout=self.settings.peer_seconds,
            )
            response.raise_for_status()
            report = response.json()
        except (httpx.HTTPError, ValueError) as error:
            last = self._last.get(name)
            entry = {"host": name, "reachable": False, "error": type(error).__name__}
            if last is not None:
                entry |= last[0] | {"reachable": False, "age_seconds": time.monotonic() - last[1]}
            return entry
        # The configured name, not the peer's own, labels its report.
        report["host"] = name
        self._last[name] = (report, time.monotonic())
        return report | {"reachable": True}

    async def pool(self, local: dict) -> dict:
        """Every host's report in display order; unreachable peers keep their last report."""

        async def report(name, url):
            return local | {"reachable": True} if url is None else await self._peer(name, url)

        hosts = await asyncio.gather(*(report(name, url) for name, url in self.settings.hosts))
        return {"via": self.settings.name, "time": local["time"], "hosts": list(hosts)}
