"""Health and load observation for operator-managed engines shared by several gateways."""

import asyncio
import logging
import math
from dataclasses import dataclass

import httpx

from .control import Controller, ExternalEndpoint
from .pool import ModelIdentity, Replica

_LOAD_GAUGES = frozenset({"vllm:num_requests_running", "vllm:num_requests_waiting"})
log = logging.getLogger(__name__)


def engine_gauges(metrics: str) -> tuple[int, int]:
    """Running and waiting requests from vLLM's Prometheus text, summed over engines."""
    totals = dict.fromkeys(_LOAD_GAUGES, 0.0)
    seen = set()
    for line in metrics.splitlines():
        if not line or line.startswith("#"):
            continue
        if "{" in line:
            name, rest = line.split("{", 1)
            sample = rest.rsplit("}", 1)[1].split()
        else:
            name, *sample = line.split()
        if name in _LOAD_GAUGES:
            totals[name] += float(sample[0])
            seen.add(name)
    if seen != _LOAD_GAUGES:
        raise ValueError("engine metrics lack the running/waiting request gauges")
    return (
        round(totals["vllm:num_requests_running"]),
        round(totals["vllm:num_requests_waiting"]),
    )


def engine_load(metrics: str) -> int:
    """Running plus waiting requests from vLLM's Prometheus text, summed over engines."""
    return sum(engine_gauges(metrics))


@dataclass(frozen=True)
class EndpointSpec:
    """A replica to keep joined while its externally managed engine stays healthy."""

    name: str
    url: str
    identity: ModelIdentity
    capacity: int = 1

    def probe_url(self, load_source: str) -> str:
        base = self.url.rstrip("/")
        base = base[: -len("/v1")] if base.endswith("/v1") else base
        return base + ("/load" if load_source == "server_load" else "/metrics")


@dataclass(frozen=True)
class MonitorSettings:
    interval_seconds: float = 1.0
    probe_seconds: float = 5.0
    failure_threshold: int = 3
    join_seconds: float = 120.0
    drain_seconds: float = 30.0
    # Retry period for endpoints that are not joined, such as unused scaler slots.
    absent_seconds: float = 10.0
    # "metrics" parses Prometheus text (~50 KiB per probe). "server_load" reads vLLM's
    # `/load` (a few bytes), which counts only when engines run with
    # `--enable-server-load-tracking`; without that flag it always reports zero.
    load_source: str = "metrics"

    def __post_init__(self):
        seconds = (
            self.interval_seconds,
            self.probe_seconds,
            self.join_seconds,
            self.drain_seconds,
            self.absent_seconds,
        )
        if not all(math.isfinite(value) and value > 0 for value in seconds):
            raise ValueError("monitor durations must be positive and finite")
        if self.failure_threshold < 1:
            raise ValueError("failure threshold must be positive")
        if self.load_source not in {"metrics", "server_load"}:
            raise ValueError("load_source must be 'metrics' or 'server_load'")


class EndpointMonitor:
    """Join healthy engines, publish their external load and recycle failed ones.

    Engines are `ExternalEndpoint`s: the monitor never starts or stops them. A replica
    that misses `failure_threshold` consecutive probes is drained at once and removed
    after its leases finish; it rejoins through the full readiness check on recovery.
    `update` changes the endpoint set and settings while `run` is active.
    """

    def __init__(
        self,
        controller: Controller,
        client: httpx.AsyncClient,
        endpoints: list[EndpointSpec],
        settings: MonitorSettings = MonitorSettings(),
    ):
        self.controller = controller
        self.client = client
        self.endpoints = _by_name(endpoints)
        self.settings = settings
        self._watchers: dict[str, asyncio.Task] = {}
        self._owned: set[asyncio.Task] = set()
        self._retiring: dict[str, asyncio.Task] = {}
        self._probed: set[str] = set()

    async def run(self):
        try:
            for name in self.endpoints:
                self._start(name)
            await asyncio.Event().wait()  # Watchers run until cancellation.
        finally:
            self._watchers.clear()
            await _cancel_all(self._tasks())

    def update(self, endpoints: list[EndpointSpec], settings: MonitorSettings):
        """Apply a new endpoint set; removals drain and keep live streams until they end.

        A capacity change applies in place. A changed URL or model identity retires the
        replica and rejoins it through the readiness check under the same name.
        """
        wanted = _by_name(endpoints)
        self.settings = settings
        for name, old in list(self.endpoints.items()):
            new = wanted.get(name)
            if new == old:
                continue
            if new is not None and (new.url, new.identity) == (old.url, old.identity):
                self.endpoints[name] = new
                replica = self.controller.pool.replicas.get(name)
                if replica is not None:
                    replica.capacity = new.capacity
                continue
            del self.endpoints[name]
            self._watchers.pop(name).cancel()
            self._retiring[name] = asyncio.create_task(self._retire(name))
        for name, endpoint in wanted.items():
            if name not in self.endpoints:
                self.endpoints[name] = endpoint
                self._start(name)

    async def wait_probed(self, timeout: float):
        """Wait until every endpoint has joined or failed a probe, at most `timeout`."""
        deadline = asyncio.get_running_loop().time() + timeout
        while not set(self.endpoints) <= self._probed:
            if asyncio.get_running_loop().time() >= deadline:
                return
            await asyncio.sleep(min(self.settings.interval_seconds, 0.1))

    def _start(self, name: str):
        task = asyncio.create_task(self._watch(name))
        self._watchers[name] = task
        self._owned.add(task)
        task.add_done_callback(self._owned.discard)

    def _tasks(self):
        return [*self._owned, *self._retiring.values()]

    async def _retire(self, name: str):
        pool = self.controller.pool
        try:
            while name in pool.replicas:
                if pool.replicas[name].state == "ready":
                    pool.drain(name)
                try:
                    await self._remove_drained(name)
                    log.info("replica %s removed from the configuration", name)
                except Exception as error:  # Retry until the last lease ends.
                    log.debug("replica %s not yet removed: %r", name, error)
                    await asyncio.sleep(self.settings.interval_seconds)
        finally:
            self._retiring.pop(name, None)

    async def _remove_drained(self, name: str):
        # Wait outside the controller lock: a stream that runs for hours must not hold
        # up other replicas joining or leaving.
        await self.controller.pool.wait_drained(name, self.settings.drain_seconds)
        await self.controller.remove(name, timeout=self.settings.drain_seconds)

    async def _probe(self, endpoint: EndpointSpec) -> int:
        source = self.settings.load_source
        response = await self.client.get(
            endpoint.probe_url(source), timeout=self.settings.probe_seconds
        )
        response.raise_for_status()
        if source == "metrics":
            return engine_load(response.text)
        load = response.json().get("server_load")
        if not isinstance(load, int) or load < 0:
            raise ValueError("engine /load lacks a nonnegative server_load")
        return load

    async def _watch(self, name: str):
        if name in self._retiring:
            # A rebound replica rejoins only after its previous binding is removed.
            await asyncio.shield(self._retiring[name])
        pool = self.controller.pool
        failures = 0
        # Python 3.10 wait_for can swallow a cancellation, so a replaced or stopped
        # watcher also exits once it is no longer the registered watcher for its name.
        while self._watchers.get(name) is asyncio.current_task():
            endpoint = self.endpoints[name]
            replica = pool.replicas.get(name)
            delay = self.settings.interval_seconds
            try:
                if replica is None:
                    # Probe first so an offline engine does not hold the controller
                    # lock for a whole readiness timeout.
                    load = await self._probe(endpoint)
                    # An engine already running requests (for example from other
                    # gateways) is loaded; a warm-up would wait behind its queue.
                    await self.controller.join(
                        Replica(name, endpoint.url, endpoint.identity, endpoint.capacity),
                        ExternalEndpoint(),
                        timeout=self.settings.join_seconds,
                        warmup=load == 0,
                    )
                    failures = 0
                    log.info("replica %s joined", name)
                elif replica.state == "draining":
                    await self._remove_drained(name)
                    log.info("replica %s removed after failed probes", name)
                else:
                    load = await self._probe(endpoint)
                    replica.external_load = max(0, load - replica.active)
                    failures = 0
            except asyncio.CancelledError:
                raise
            except Exception as error:  # Keep watching through any probe or join failure.
                if replica is not None and replica.state == "ready":
                    failures += 1
                    if failures >= self.settings.failure_threshold:
                        pool.drain(name)
                        log.warning("replica %s drained: %r", name, error)
                else:
                    delay = self.settings.absent_seconds
                    log.debug("replica %s unavailable: %r", name, error)
            self._probed.add(name)
            await asyncio.sleep(delay)


async def _cancel_all(tasks: list[asyncio.Task]):
    pending = set(tasks)
    while pending:
        for task in pending:
            task.cancel()
        # Repeat: Python 3.10 wait_for can swallow one cancellation.
        _, pending = await asyncio.wait(pending, timeout=0.1)


def _by_name(endpoints: list[EndpointSpec]) -> dict[str, EndpointSpec]:
    named = {endpoint.name: endpoint for endpoint in endpoints}
    if len(named) != len(endpoints):
        raise ValueError("endpoint names must be unique")
    return named
