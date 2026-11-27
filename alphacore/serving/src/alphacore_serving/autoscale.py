"""Launch engine replicas onto local GPUs that stay idle; never stop what was launched.

A GPU is idle when it has no compute process and uses less memory than the
threshold; used memory includes driver-held memory no process owns (see `gpumemory`).
Once `gpus_per_replica` GPUs have been idle for `idle_seconds`, the scaler runs the
operator's launch command for a free slot. With `gpu_memory_utilization` set, an idle
GPU counts towards a group only if that fraction of its usable memory is free; a GPU
short of it is reported once and starts its idle window when the memory is back. The
check uses the same nvidia-smi figures as the idle threshold (not CUDA's free memory),
so it only matters when `idle_memory_mib` exceeds (1 - fraction) x usable memory; the
driver-memory accounting in `gpumemory` is what keeps leaked memory from looking idle.
Any idle GPUs may form a group; groups inside one `gpu_domains` entry (for example GPUs
behind one PCIe switch) are formed first. The command must start a detached service
(for example `systemd-run --user`) and return. Launched engines are ordinary external
endpoints: the monitor joins them when they answer, and every gateway that lists the
slot routes to them. Releasing GPUs is an operator decision; this module never stops
an engine.
"""

import asyncio
import logging
import math
import socket
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from .gpumemory import gpu_rows, smi_query

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Gpu:
    index: int
    uuid: str
    memory_used_mib: int
    has_process: bool
    # Memory CUDA can allocate on the card (total minus the driver's reserve); 0: unknown.
    memory_total_mib: int = 0

    @property
    def memory_free_mib(self) -> int:
        return self.memory_total_mib - self.memory_used_mib


def read_gpus() -> list[Gpu]:
    """Inventory local NVIDIA GPUs with nvidia-smi, including other users' processes."""
    busy = {row[0] for row in smi_query("--query-compute-apps=gpu_uuid")}
    return [
        Gpu(
            int(row["index"]),
            row["uuid"],
            row["memory_used_mib"],
            row["uuid"] in busy,
            int(row["memory.total"]) - row["memory_reserved_mib"],
        )
        for row in gpu_rows("index", "uuid", "memory.total")
    ]


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


@dataclass(frozen=True)
class ScalerSettings:
    # Replica names (from the gateway configuration) this host may launch, in order.
    slots: tuple[str, ...]
    # Launch argv; {name}, {port}, {gpus} and {gpu_uuids} are substituted per launch.
    launch: tuple[str, ...]
    gpus_per_replica: int = 1
    idle_seconds: float = 1800.0
    idle_memory_mib: int = 1024
    interval_seconds: float = 30.0
    # A slot whose engine has not opened its port this long after launch may be retried.
    startup_grace_seconds: float = 1200.0
    # GPU indices the scaler must never claim, e.g. cards reserved for other work.
    exclude_gpus: tuple[int, ...] = ()
    # Sets of well-connected GPUs; groups stay inside one set while they can.
    gpu_domains: tuple[tuple[int, ...], ...] = ()
    # Fraction of each GPU's memory the launched engine claims at startup (for vLLM,
    # its --gpu-memory-utilization). When set, an idle GPU joins a group only if that
    # much of its usable memory is free.
    gpu_memory_utilization: float | None = None

    def __post_init__(self):
        durations = (self.idle_seconds, self.interval_seconds, self.startup_grace_seconds)
        if not all(math.isfinite(value) and value > 0 for value in durations):
            raise ValueError("scaler durations must be positive and finite")
        if self.gpus_per_replica < 1 or self.idle_memory_mib < 0:
            raise ValueError("GPU group size and memory threshold must be valid")
        if self.gpu_memory_utilization is not None and not (0 < self.gpu_memory_utilization <= 1):
            raise ValueError("gpu_memory_utilization must be in (0, 1]")
        if not self.slots or not self.launch:
            raise ValueError("scaler requires slots and a launch command")


def pick_groups(
    ready: set[int], size: int, domains: tuple[tuple[int, ...], ...] = ()
) -> list[list[int]]:
    """Split ready GPU indices into groups of `size`, inside each domain first.

    GPUs left over in their domains (or listed in none) then group in index order, so
    no complete group of idle GPUs is left unused.
    """
    groups, rest = [], set(ready)
    for domain in domains:
        members = sorted(rest & set(domain))
        whole = len(members) - len(members) % size
        groups += [members[start : start + size] for start in range(0, whole, size)]
        rest -= set(members[:whole])
    members = sorted(rest)
    whole = len(members) - len(members) % size
    groups += [members[start : start + size] for start in range(0, whole, size)]
    return sorted(groups)


def slot_ports(settings: ScalerSettings, slot_urls: dict[str, str]) -> dict[str, int]:
    """Validate that every slot is a configured replica with an explicit port."""
    missing = set(settings.slots) - slot_urls.keys()
    if missing:
        raise ValueError(f"scaler slots are not configured replicas: {sorted(missing)}")
    ports = {name: urlsplit(slot_urls[name]).port for name in settings.slots}
    if None in ports.values():
        raise ValueError("scaler slot URLs must name an explicit port")
    return ports


class IdleGpuScaler:
    def __init__(
        self,
        settings: ScalerSettings,
        slot_urls: dict[str, str],
        *,
        read=read_gpus,
        port_open=_port_open,
        clock=time.monotonic,
        wall=time.time,
    ):
        self.ports = slot_ports(settings, slot_urls)
        self.settings = settings
        # GPU index -> wall-clock end of a hold (None: held until an end is set). A held
        # GPU counts as busy, so its idle window starts only when the hold ends.
        self.holds: dict[int, float | None] = {}
        self._read = read
        self._port_open = port_open
        self._clock = clock
        self._wall = wall
        self._idle_since: dict[str, float] = {}
        self._launched_at: dict[str, float] = {}
        # UUIDs of idle GPUs already reported as lacking the engine's free memory.
        self._short: set[str] = set()

    def update(self, settings: ScalerSettings, slot_urls: dict[str, str]):
        """Apply new settings; idle timers and launch history carry over."""
        self.ports = slot_ports(settings, slot_urls)
        self.settings = settings

    def held(self) -> set[int]:
        wall = self._wall()
        return {index for index, until in self.holds.items() if until is None or until > wall}

    def idle_for(self, uuid: str) -> float | None:
        """Seconds a GPU has been idle as of the last scan; None if busy or not yet seen."""
        since = self._idle_since.get(uuid)
        return None if since is None else self._clock() - since

    def plan(self) -> list[tuple[str, list[Gpu]]]:
        """Update idle timers and return (slot, GPU group) pairs ready to launch."""
        now = self._clock()
        gpus = sorted(self._read(), key=lambda gpu: gpu.index)
        held = self.held()
        for gpu in gpus:
            if (
                gpu.has_process
                or gpu.memory_used_mib >= self.settings.idle_memory_mib
                or gpu.index in held
            ):
                self._idle_since.pop(gpu.uuid, None)
                self._short.discard(gpu.uuid)
            elif self._short_of_memory(gpu):
                # Its window starts only once the engine's memory is free; other idle
                # GPUs keep their windows and group without it.
                self._idle_since.pop(gpu.uuid, None)
            else:
                self._idle_since.setdefault(gpu.uuid, now)
                self._short.discard(gpu.uuid)
        ready = {
            gpu.index
            for gpu in gpus
            if gpu.uuid in self._idle_since
            and now - self._idle_since[gpu.uuid] >= self.settings.idle_seconds
            and gpu.index not in self.settings.exclude_gpus
        }
        by_index = {gpu.index: gpu for gpu in gpus}
        groups = [
            [by_index[index] for index in group]
            for group in pick_groups(
                ready, self.settings.gpus_per_replica, self.settings.gpu_domains
            )
        ]
        free = [
            slot
            for slot in self.settings.slots
            if not self._port_open(self.ports[slot])
            and now - self._launched_at.get(slot, -math.inf) >= self.settings.startup_grace_seconds
        ]
        return list(zip(free, groups))

    def _short_of_memory(self, gpu: Gpu) -> bool:
        """Whether an otherwise idle GPU lacks the free memory the engine claims at
        startup; reported once per GPU until it has the memory again."""
        fraction = self.settings.gpu_memory_utilization
        if fraction is None or gpu.memory_total_mib <= 0:
            return False
        needed = math.ceil(gpu.memory_total_mib * fraction)
        if gpu.memory_free_mib >= needed:
            return False
        if gpu.uuid not in self._short:
            self._short.add(gpu.uuid)
            log.warning(
                "GPU %s is idle but has %s MiB free, below the %s MiB (%s of %s MiB) an "
                "engine claims; not launching on it until that much is free",
                gpu.index,
                gpu.memory_free_mib,
                needed,
                fraction,
                gpu.memory_total_mib,
            )
        return True

    def argv(self, slot: str, group: list[Gpu]) -> list[str]:
        values = {
            "{name}": slot,
            "{port}": str(self.ports[slot]),
            "{gpus}": ",".join(str(gpu.index) for gpu in group),
            "{gpu_uuids}": ",".join(gpu.uuid for gpu in group),
        }
        result = []
        for argument in self.settings.launch:
            for placeholder, value in values.items():
                argument = argument.replace(placeholder, value)
            result.append(argument)
        return result

    async def launch(self, slot: str, group: list[Gpu]):
        now = self._clock()
        self._launched_at[slot] = now
        for gpu in group:
            # A failed or crashed launch must wait for a fresh idle window.
            self._idle_since.pop(gpu.uuid, None)
        argv = self.argv(slot, group)
        log.warning("launching %s on GPUs %s", slot, [gpu.index for gpu in group])
        process = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
        try:
            _, error = await asyncio.wait_for(process.communicate(), 120)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            log.error("launch command for %s did not return; it must detach", slot)
            return
        if process.returncode:
            log.error("launch of %s failed (%s): %s", slot, process.returncode, error[-500:])

    async def run(self):
        while True:
            try:
                for slot, group in await asyncio.to_thread(self.plan):
                    await self.launch(slot, group)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # Keep scanning through transient nvidia-smi failures.
                log.warning("GPU scan failed: %r", error)
            await asyncio.sleep(self.settings.interval_seconds)
