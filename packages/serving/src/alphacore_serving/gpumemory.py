"""GPU inventory from nvidia-smi, counting memory that no process owns.

`nvidia-smi --query-gpu=memory.used` can leave out memory the driver still holds
after the process that allocated it has exited (for example leaked BAR1-mapped
allocations): such a card can show a few MiB in use while CUDA finds gigabytes
missing, and the figure may even differ between a query over all GPUs and a query
for one GPU. The BAR1 section of `nvidia-smi -q -d MEMORY` still counts that memory,
so a GPU's used memory is taken as the largest of the query figure and the
framebuffer and BAR1 "Used" figures of the memory report. Every BAR1 mapping is
backed by framebuffer memory, so this never counts memory that is not in use.
"""

import re
import subprocess
from dataclasses import dataclass


def smi_query(*arguments: str) -> list[list[str]]:
    """Rows of `nvidia-smi <arguments> --format=csv,noheader,nounits`."""
    result = subprocess.run(
        ["nvidia-smi", *arguments, "--format=csv,noheader,nounits"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return [line.split(", ") for line in result.stdout.splitlines() if line.strip()]


def bus_id(value: str) -> str:
    """Canonical PCI bus ID: `0000:3d:00.0` and `00000000:3D:00.0` compare equal.

    Raises ValueError for text that is not a PCI bus ID."""
    match = re.fullmatch(r"([0-9A-F]{4,8}):([0-9A-F]{2}:[0-9A-F]{2}\.[0-7])", value.strip().upper())
    if match is None:
        raise ValueError(f"not a PCI bus ID: {value!r}")
    return f"{int(match[1], 16):08X}:{match[2]}"


@dataclass(frozen=True)
class DriverMemory:
    # Larger of the framebuffer and BAR1 "Used" figures, MiB.
    used_mib: int
    # Framebuffer the driver reserves for itself (not allocatable by CUDA), MiB.
    reserved_mib: int


def parse_memory_report(text: str) -> dict[str, DriverMemory]:
    """PCI bus ID -> memory in use, from the text of `nvidia-smi -q -d MEMORY`.

    Only the GPU's own sections count: a section nested deeper (such as a MIG device's
    memory under `MIG Devices`) is skipped, and so is any other line starting with
    `GPU ` that does not name a PCI bus ID (for example an error message)."""
    figures: dict[str, dict[str, int]] = {}
    current, section, level = None, None, None
    for line in text.splitlines():
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if line.startswith("GPU "):
            try:
                current = figures.setdefault(bus_id(line[4:]), {})
            except ValueError:
                current = None
            section, level = None, None
        elif current is None or not stripped:
            continue
        elif level is None or indent <= level:
            # A line at the GPU's own level: a section header or a plain field.
            level = indent if level is None else level
            section = {"FB Memory Usage": "fb", "BAR1 Memory Usage": "bar1"}.get(stripped)
        elif section is not None and ":" in stripped:
            name, value = (part.strip() for part in stripped.split(":", 1))
            number = value.split()[0] if value else ""
            if name in ("Used", "Reserved") and number.isdigit():
                current[f"{section} {name}"] = int(number)
        elif ":" not in stripped:
            section = None  # a nested section header, e.g. one MIG device
    return {
        bus: DriverMemory(
            max(values.get("fb Used", 0), values.get("bar1 Used", 0)),
            values.get("fb Reserved", 0),
        )
        for bus, values in figures.items()
    }


def read_driver_memory() -> dict[str, DriverMemory]:
    result = subprocess.run(
        ["nvidia-smi", "-q", "-d", "MEMORY"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return parse_memory_report(result.stdout)


def gpu_rows(*fields: str, query=smi_query, driver=read_driver_memory) -> list[dict]:
    """One dict per GPU with the requested `--query-gpu` fields (strings), plus
    `memory_used_mib` (the largest figure, see the module docstring) and
    `memory_reserved_mib`. Costs two nvidia-smi calls for all GPUs together."""
    names = ("pci.bus_id", "memory.used", *fields)
    memory = driver()
    rows = []
    for values in query(f"--query-gpu={','.join(names)}"):
        row = dict(zip(names, values))
        try:
            found = memory.get(bus_id(row["pci.bus_id"]), DriverMemory(0, 0))
        except ValueError:
            found = DriverMemory(0, 0)
        row["memory_used_mib"] = max(int(row["memory.used"]), found.used_mib)
        row["memory_reserved_mib"] = found.reserved_mib
        rows.append(row)
    return rows
