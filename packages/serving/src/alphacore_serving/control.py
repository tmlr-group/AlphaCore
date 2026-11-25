"""Explicit allocation/load/readiness/drain/release; no implicit autoscaling."""

import asyncio
from typing import Protocol

import httpx

from .pool import Pool, Replica


class Resource(Protocol):
    """Deployment-owned allocation; release must be idempotent after partial allocate."""

    async def allocate(self) -> None: ...
    async def release(self) -> None: ...


class ExternalEndpoint:
    """Observe an externally owned endpoint; never stop or claim its resources."""

    async def allocate(self):
        pass

    async def release(self):
        pass


class Controller:
    def __init__(self, pool: Pool, client: httpx.AsyncClient, *, journal=None):
        self.pool = pool
        self.client = client
        self._resources: dict[str, Resource] = {}
        self._lock = asyncio.Lock()
        self.journal = None
        if journal is not None:
            from .persistent import Journal

            if pool.replicas:
                raise ValueError("durable recovery requires an initially empty pool")
            self.journal = Journal(journal)
        self._recovered = self.journal is None or not self.journal.entries

    async def join(
        self, replica: Replica, resource: Resource, *, timeout: float = 60, warmup: bool = True
    ):
        """Admit a replica after readiness: its model list and, with `warmup`, a one-token
        completion. Skip the warm-up only for an engine known to be serving already."""
        # Serialize control operations, not requests. One controller owns the pool.
        async with self._lock:
            if not self._recovered:
                raise RuntimeError("recover the durable controller before joining replicas")
            if replica.name in self.pool.replicas:
                raise ValueError("replica already registered")
            if replica.state != "loading" or replica.active:
                raise ValueError("new replicas must start loading with no active requests")
            if self.journal is not None:
                self.journal.add(replica, resource)
            self.pool.add(replica)
            self._resources[replica.name] = resource
            try:
                await asyncio.wait_for(self._load(replica, resource, warmup), timeout)
                if self.journal is not None:
                    self.journal.transition(replica.name, "ready")
                self.pool.ready(replica.name)
            except BaseException:
                self.pool.drain(replica.name)
                # Do not delete ownership until release has succeeded. A failed release
                # stays draining and can be retried by remove/reconcile.
                try:
                    if self.journal is not None:
                        self.journal.transition(replica.name, "draining")
                finally:
                    await asyncio.shield(resource.release())
                if self.journal is not None:
                    self.journal.remove(replica.name)
                self.pool.remove(replica.name)
                del self._resources[replica.name]
                raise

    async def _load(self, replica: Replica, resource: Resource, warmup: bool = True):
        await resource.allocate()
        while True:
            try:
                response = await self.client.get(f"{replica.url.rstrip('/')}/models")
                response.raise_for_status()
                models = response.json()["data"]
                if not any(model["id"] == replica.identity.name for model in models):
                    raise ValueError("ready endpoint does not advertise the pinned model")
                if not warmup:
                    return
                # Listing a lazily loaded model is not readiness. Execute a bounded
                # warm-up before admitting user requests to the replica.
                warmup = await self.client.post(
                    f"{replica.url.rstrip('/')}/chat/completions",
                    json={
                        "model": replica.identity.name,
                        "messages": [{"role": "user", "content": "."}],
                        "max_tokens": 1,
                        "temperature": 0,
                        "stream": False,
                    },
                )
                warmup.raise_for_status()
                if warmup.json().get("model") != replica.identity.name:
                    raise ValueError("warm-up response does not match the pinned model")
                return
            except (httpx.TransportError, httpx.HTTPStatusError):
                await asyncio.sleep(0.1)

    async def remove(self, name: str, *, timeout: float = 60):
        async with self._lock:
            if name not in self._resources:
                raise ValueError("controller does not own this replica")
            if self.journal is not None:
                self.journal.transition(name, "draining")
            await self.pool.wait_drained(name, timeout)
            await self._resources[name].release()
            if self.journal is not None:
                self.journal.remove(name)
            self.pool.remove(name)
            del self._resources[name]

    async def reconcile(self, *, desired: set[str], timeout: float = 60):
        """Retry release of unwanted owned replicas; never adopt unknown resources."""
        if desired - self._resources.keys():
            raise ValueError("join desired replicas explicitly before reconciliation")
        for name in list(self._resources):
            if name not in desired:
                await self.remove(name, timeout=timeout)

    async def recover(self, *, timeout: float = 60):
        """Reclaim previous allocations before routing; never replay interrupted work.

        Old streams belonged to the lost controller. They are invalidated, not
        assumed complete or resumed. Explicit join performs fresh model readiness.
        """
        if self.journal is None or self._recovered:
            return
        async with self._lock:
            restored = self.journal.restore()
            for replica, resource in restored:
                if replica.name not in self._resources:
                    self.pool.add(replica)
                    self.pool.drain(replica.name)
                    self._resources[replica.name] = resource
        await self.reconcile(desired=set(), timeout=timeout)
        self._recovered = True

    def close(self):
        """Release the single-controller lock only after owned allocations are gone."""
        if self._resources:
            raise RuntimeError("reconcile owned resources before closing the controller")
        if self.journal is not None:
            self.journal.close()
