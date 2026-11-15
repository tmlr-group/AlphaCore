"""Single-controller admission, fair tenant queues and explicit replica draining."""

import asyncio
import math
from collections import deque
from dataclasses import dataclass, field


class AdmissionError(Exception):
    """A bounded admission or lifecycle operation could not complete."""


@dataclass(frozen=True)
class ModelIdentity:
    name: str
    revision: str
    runtime: str

    def __post_init__(self):
        if not all((self.name, self.revision, self.runtime)):
            raise ValueError("model, revision and runtime identity are required")


@dataclass
class Replica:
    name: str
    url: str
    identity: ModelIdentity
    capacity: int = 1
    state: str = "loading"
    active: int = 0

    def __post_init__(self):
        if self.capacity < 1 or not self.name:
            raise ValueError("replica name and positive capacity are required")
        if not self.url.startswith(("http://", "https://")):
            raise ValueError("replica URL must use HTTP(S)")


@dataclass(frozen=True)
class Tenant:
    max_active: int = 1
    max_queued: int = 8

    def __post_init__(self):
        if self.max_active < 1 or self.max_queued < 1:
            raise ValueError("tenant limits must be positive")


@dataclass
class _Waiter:
    identity: ModelIdentity
    future: asyncio.Future
    deadline: float
    excluded: frozenset[str]


@dataclass
class Pool:
    tenants: dict[str, Tenant]
    max_queued: int = 64
    replicas: dict[str, Replica] = field(default_factory=dict, init=False)
    _queues: dict[str, deque] = field(default_factory=dict, init=False)
    _active: dict[str, int] = field(default_factory=dict, init=False)
    _rotation: deque = field(default_factory=deque, init=False)
    _changed: asyncio.Event = field(default_factory=asyncio.Event, init=False)

    def __post_init__(self):
        if self.max_queued < 1 or not self.tenants:
            raise ValueError("pool requires tenants and a positive queue limit")
        self.tenants = dict(self.tenants)
        self._active = dict.fromkeys(self.tenants, 0)
        self._queues = {tenant: deque() for tenant in self.tenants}

    def add(self, replica: Replica):
        if replica.name in self.replicas:
            raise ValueError("replica already registered")
        if replica.state != "loading" or replica.active:
            raise ValueError("new replicas must start loading with no active requests")
        self.replicas[replica.name] = replica

    def ready(self, name: str):
        replica = self.replicas[name]
        if replica.state != "loading":
            raise ValueError("only loading replicas can join")
        replica.state = "ready"
        self._dispatch()

    def _dispatch(self):
        # One grant per tenant per round, skipping tenants at their own cap.
        while self._rotation:
            granted = False
            for _ in range(len(self._rotation)):
                tenant = self._rotation.popleft()
                queue = self._queues[tenant]
                while queue and (
                    queue[0].future.done() or queue[0].deadline <= asyncio.get_running_loop().time()
                ):
                    waiter = queue.popleft()
                    if not waiter.future.done():
                        waiter.future.set_exception(AdmissionError("queue deadline expired"))
                if not queue:
                    continue
                waiter = queue[0]
                candidates = [
                    r
                    for r in self.replicas.values()
                    if r.state == "ready"
                    and r.identity == waiter.identity
                    and r.active < r.capacity
                    and r.name not in waiter.excluded
                ]
                if self._active[tenant] < self.tenants[tenant].max_active and candidates:
                    replica = min(candidates, key=lambda r: (r.active / r.capacity, r.name))
                    queue.popleft()
                    replica.active += 1
                    self._active[tenant] += 1
                    waiter.future.set_result(replica)
                    granted = True
                if queue:
                    self._rotation.append(tenant)
                if granted:
                    break
            if not granted:
                break
        self._changed.set()

    async def acquire(
        self,
        tenant: str,
        identity: ModelIdentity,
        deadline: float,
        excluded: frozenset[str] = frozenset(),
    ) -> Replica:
        if tenant not in self.tenants:
            raise AdmissionError("unknown tenant")
        if not math.isfinite(deadline) or deadline <= asyncio.get_running_loop().time():
            raise AdmissionError("request deadline expired")
        if sum(map(len, self._queues.values())) >= self.max_queued:
            raise AdmissionError("global queue full")
        if len(self._queues[tenant]) >= self.tenants[tenant].max_queued:
            raise AdmissionError("tenant queue full")
        future = asyncio.get_running_loop().create_future()
        waiter = _Waiter(identity, future, deadline, excluded)
        queue = self._queues[tenant]
        if tenant not in self._rotation:
            self._rotation.append(tenant)
        queue.append(waiter)
        self._dispatch()

        def expire():
            if not future.done():
                future.set_exception(asyncio.TimeoutError())

        timer = asyncio.get_running_loop().call_at(deadline, expire)
        try:
            # Await directly: Python 3.10 wait_for can swallow external cancellation
            # when the inner future completes in the same event-loop turn.
            return await future
        except BaseException:
            if future.done() and not future.cancelled() and future.exception() is None:
                self.release(tenant, future.result())
            else:
                future.cancel()
            if waiter in queue:
                queue.remove(waiter)
            self._dispatch()
            raise
        finally:
            timer.cancel()

    def release(self, tenant: str, replica: Replica):
        if replica.active <= 0 or self._active[tenant] <= 0:
            raise ValueError("unbalanced request release")
        replica.active -= 1
        self._active[tenant] -= 1
        self._dispatch()

    def drain(self, name: str):
        self.replicas[name].state = "draining"
        self._dispatch()

    async def wait_drained(self, name: str, timeout: float):
        replica = self.replicas[name]
        self.drain(name)

        async def wait():
            while replica.active:
                self._changed.clear()
                await self._changed.wait()

        await asyncio.wait_for(wait(), timeout)

    def remove(self, name: str):
        replica = self.replicas[name]
        if replica.active or replica.state == "ready":
            raise ValueError("drain replica before removing it")
        del self.replicas[name]
        self._dispatch()

    def snapshot(self):
        return {
            "replicas": {
                name: {
                    "state": r.state,
                    "active": r.active,
                    "model": r.identity.name,
                    "revision": r.identity.revision,
                }
                for name, r in self.replicas.items()
            },
            "tenants": {
                name: {"active": self._active[name], "queued": len(queue)}
                for name, queue in self._queues.items()
            },
        }
