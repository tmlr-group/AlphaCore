"""Requests and failures per tenant over the last day, kept across gateway processes.

Each gateway process counts its own generation requests in 10-minute buckets. With a
directory, it writes them to its own file there, and totals add up every process's
file, so a handover to a new gateway process keeps the last day's counts.
"""

import json
import logging
import os
import time

log = logging.getLogger(__name__)
BUCKET_SECONDS = 600
WINDOW_SECONDS = 86400


class Usage:
    def __init__(self, directory: str | None = None, *, clock=time.time):
        self.directory = directory
        self._clock = clock
        # Unique per instance: a successor process may reuse a predecessor's PID.
        self._name = f"usage-{os.getpid()}-{time.monotonic_ns()}.json"
        # tenant -> bucket start (epoch seconds) -> [requests, failures]
        self._buckets: dict[str, dict[int, list[int]]] = {}
        self._dirty = False

    def record(self, tenant: str, failed: bool):
        start = int(self._clock() // BUCKET_SECONDS * BUCKET_SECONDS)
        counts = self._buckets.setdefault(tenant, {}).setdefault(start, [0, 0])
        counts[0] += 1
        counts[1] += int(failed)
        self._dirty = True

    def _cutoff(self) -> float:
        # A bucket counts while any part of it lies within the window.
        return self._clock() - WINDOW_SECONDS - BUCKET_SECONDS

    def save(self):
        """Write this process's counts to its own file (atomically) when they changed."""
        cutoff = self._cutoff()
        for buckets in self._buckets.values():
            for start in [start for start in buckets if start <= cutoff]:
                del buckets[start]
        if not self.directory or not self._dirty:
            return
        os.makedirs(self.directory, exist_ok=True)
        path = os.path.join(self.directory, self._name)
        with open(path + ".tmp", "w") as file:
            json.dump({tenant: dict(buckets) for tenant, buckets in self._buckets.items()}, file)
        os.replace(path + ".tmp", path)
        self._dirty = False

    def _others(self) -> list[dict]:
        """Counts saved by other gateway processes; files older than the window go."""
        if not self.directory or not os.path.isdir(self.directory):
            return []
        cutoff, found = self._cutoff(), []
        for name in os.listdir(self.directory):
            if name == self._name or not (name.startswith("usage-") and name.endswith(".json")):
                continue
            path = os.path.join(self.directory, name)
            try:
                if os.stat(path).st_mtime <= cutoff:
                    os.remove(path)
                    continue
                with open(path) as file:
                    found.append(json.load(file))
            except (OSError, ValueError) as error:
                log.debug("skipping usage file %s: %r", name, error)
        return found

    def totals(self) -> dict[str, dict[str, int]]:
        """{tenant: {"requests": n, "failed": m}} over the last day, from every process."""
        cutoff, totals = self._cutoff(), {}
        for source in [self._buckets, *self._others()]:
            if not isinstance(source, dict):
                continue
            for tenant, buckets in source.items():
                for start, counts in buckets.items():
                    if float(start) > cutoff:
                        total = totals.setdefault(tenant, {"requests": 0, "failed": 0})
                        total["requests"] += int(counts[0])
                        total["failed"] += int(counts[1])
        return totals
