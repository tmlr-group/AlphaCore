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


def engine_load(metrics: str) -> int:
    """Running plus waiting requests from vLLM's Prometheus text, summed over engines."""
    total = 0.0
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
            total += float(sample[0])
            seen.add(name)
    if seen != _LOAD_GAUGES:
        raise ValueError("engine metrics lack the running/waiting request gauges")
    return round(total)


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
    """

    def __init__(
        self,
        controller: Controller,
        client: httpx.AsyncClient,
        endpoints: list[EndpointSpec],
        settings: MonitorSettings = MonitorSettings(),
    ):
        if len({endpoint.name for endpoint in endpoints}) != len(endpoints):
            raise ValueError("endpoint names must be unique")
        self.controller = controller
        self.client = client
        self.endpoints = list(endpoints)
        self.settings = settings

    async def run(self):
        await asyncio.gather(*(self._watch(endpoint) for endpoint in self.endpoints))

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

    async def _watch(self, endpoint: EndpointSpec):
        pool = self.controller.pool
        failures = 0
        while True:
            replica = pool.replicas.get(endpoint.name)
            delay = self.settings.interval_seconds
            try:
                if replica is None:
                    # Probe first so an offline engine does not hold the controller
                    # lock for a whole readiness timeout.
                    await self._probe(endpoint)
                    await self.controller.join(
                        Replica(endpoint.name, endpoint.url, endpoint.identity, endpoint.capacity),
                        ExternalEndpoint(),
                        timeout=self.settings.join_seconds,
                    )
                    failures = 0
                    log.info("replica %s joined", endpoint.name)
                elif replica.state == "draining":
                    await self.controller.remove(endpoint.name, timeout=self.settings.drain_seconds)
                    log.info("replica %s removed after failed probes", endpoint.name)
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
                        pool.drain(endpoint.name)
                        log.warning("replica %s drained: %r", endpoint.name, error)
                else:
                    delay = self.settings.absent_seconds
                    log.debug("replica %s unavailable: %r", endpoint.name, error)
            await asyncio.sleep(delay)
