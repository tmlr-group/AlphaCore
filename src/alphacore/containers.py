"""Run an untrusted Python function in a fresh, bounded, offline Docker container.

Only source and the function name cross stdin. No host directory, Docker socket,
credential, evaluator, or optimizer state is mounted into the candidate. Results
are untrusted JSON values; a separate scorer must validate and recompute rewards.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import selectors
import shutil
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass

_IMAGE_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
_CONTAINER_ID = re.compile(r"^[0-9a-f]{64}$")
_RESOURCE_PROBE = """
from pathlib import Path
import importlib.metadata
import os
import platform
import socket
def probe():
    root = Path('/sys/fs/cgroup')
    result = {name: (root / name).read_text().strip()
              for name in ('memory.max', 'memory.swap.max', 'pids.max', 'cpu.max')}
    result['dependencies'] = {'python': platform.python_version()}
    for name in ('numpy', 'scipy'):
        try:
            result['dependencies'][name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result['dependencies'][name] = None
    result['uid'] = os.getuid()
    result['interfaces'] = sorted(name for _, name in socket.if_nameindex())
    result['interface_flags'] = {
        name: int((Path('/sys/class/net') / name / 'flags').read_text().strip(), 16)
        for name in result['interfaces']}
    routes4 = [line.split() for line in Path('/proc/net/route').read_text().splitlines()]
    routes6 = [line.split() for line in Path('/proc/net/ipv6_route').read_text().splitlines()]
    if not routes4 or routes4[0][0] != 'Iface' or any(len(row) != 11 for row in routes4):
        raise RuntimeError('Malformed IPv4 route table')
    if any(len(row) != 10 for row in routes6):
        raise RuntimeError('Malformed IPv6 route table')
    result['route_interfaces'] = {'ipv4': [row[0] for row in routes4[1:]],
                                  'ipv6': [row[-1] for row in routes6]}
    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
    result['privileges'] = {key: status[key].strip() for key in ('CapEff', 'NoNewPrivs', 'Seccomp')}
    result['mounts'] = {row.split()[1]: sorted(option for option in row.split()[3].split(',')
                        if option in ('ro', 'rw', 'nosuid', 'nodev', 'noexec')
                        or option.startswith('size='))
                        for row in Path('/proc/mounts').read_text().splitlines()
                        if row.split()[1] in ('/', '/tmp')}
    return result
"""

# Candidate code may modify this process. Its output is never a trusted reward:
# only bounded JSON is returned to an independent host-side verifier.
_FUNCTION_RUNNER = r"""
import contextlib
import importlib.util
import json
import sys

request = json.load(sys.stdin)
path = '/tmp/candidate.py'
with open(path, 'w', encoding='utf-8') as output:
    output.write(request['source'])
with contextlib.redirect_stdout(sys.stderr):
    spec = importlib.util.spec_from_file_location('candidate', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = getattr(module, request['function'])()

def convert(value):
    if hasattr(value, 'tolist'):
        return value.tolist()
    raise TypeError('Function output must be JSON serializable')

sys.stdout.write(json.dumps(result, default=convert, allow_nan=False))
"""


class ContainerRuntimeError(RuntimeError):
    """A container was not attributable to a completed candidate measurement."""


class _CandidateLimit(Exception):
    pass


def _network_isolated(probe):
    """Dormant kernel tunnel devices are allowed only without external routes."""
    interfaces = probe.get("interfaces")
    flags = probe.get("interface_flags")
    routes = probe.get("route_interfaces")
    if (
        not isinstance(interfaces, list)
        or not all(isinstance(name, str) and name for name in interfaces)
        or len(set(interfaces)) != len(interfaces)
        or "lo" not in interfaces
        or not isinstance(flags, dict)
        or set(flags) != set(interfaces)
        or any(type(value) is not int or value < 0 for value in flags.values())
        or not flags["lo"] & 8
        or any(value & 1 for name, value in flags.items() if name != "lo")
        or not isinstance(routes, dict)
        or set(routes) != {"ipv4", "ipv6"}
    ):
        return False
    return all(
        isinstance(names, list) and all(name == "lo" for name in names) for names in routes.values()
    )


@dataclass(frozen=True)
class ContainerProgramResult:
    value: object | None
    candidate_error: str | None
    container_id: str
    image_id: str
    wall_seconds: float
    stderr_truncated: bool = False


@dataclass(frozen=True)
class ContainerProgramConfig:
    image: str
    docker: str = "docker"
    docker_host: str | None = None
    cpus: float = 1.0
    memory_mb: int = 512
    pids: int = 64
    tmpfs_mb: int = 64
    output_bytes: int = 65536
    timeout_seconds: float = 120.0

    def __post_init__(self):
        if not _IMAGE_ID.fullmatch(self.image):
            raise ValueError("Container image must be an immutable sha256 image ID")
        if not isinstance(self.docker, str) or not self.docker:
            raise ValueError("Docker executable must be explicit")
        if self.docker_host is not None and (
            not self.docker_host.startswith("unix:///") or "\n" in self.docker_host
        ):
            raise ValueError("docker_host must be an explicit local unix:/// socket")
        for name in ("cpus", "timeout_seconds"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (float, int)):
                raise ValueError(f"{name} must be positive and finite")
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be positive and finite")
        for name in ("memory_mb", "pids", "tmpfs_mb", "output_bytes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")


def _client(config: ContainerProgramConfig) -> list[str]:
    executable = shutil.which(config.docker)
    if executable is None:
        raise ContainerRuntimeError("Docker executable is unavailable")
    return [executable, *(("--host", config.docker_host) if config.docker_host else ())]


def _environment() -> dict[str, str]:
    # In particular, do not inherit model keys, DOCKER_HOST or registry settings.
    return {"PATH": os.defpath, "LANG": "C.UTF-8", "HOME": "/nonexistent"}


def _control(command: list[str], *, timeout=30) -> str:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, env=_environment(), timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ContainerRuntimeError(
            f"Docker control request failed ({type(exc).__name__})"
        ) from exc
    if result.returncode:
        raise ContainerRuntimeError(
            "Docker control request failed; no candidate score is available"
        )
    return result.stdout.strip()


def resolve_image(image: str, *, docker="docker", docker_host=None) -> str:
    """Resolve an already-present image; never pull or build implicitly."""
    if not isinstance(image, str) or not image or image.startswith("-"):
        raise ValueError("Container image reference must be non-empty and not an option")
    config = ContainerProgramConfig("sha256:" + "0" * 64, docker=docker, docker_host=docker_host)
    resolved = _control([*_client(config), "image", "inspect", "--format", "{{.Id}}", image])
    if not _IMAGE_ID.fullmatch(resolved):
        raise ContainerRuntimeError("Docker did not resolve one immutable image ID")
    return resolved


def _exchange(process: subprocess.Popen, payload: bytes, timeout: float, limit: int):
    deadline = time.monotonic() + timeout
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    with selectors.DefaultSelector() as selector:
        for stream, name in ((process.stdout, "stdout"), (process.stderr, "stderr")):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, name)
        os.set_blocking(process.stdin.fileno(), False)
        selector.register(process.stdin, selectors.EVENT_WRITE, "stdin")
        position = 0
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _CandidateLimit("Candidate exceeded container wall-time limit")
            for key, _ in selector.select(min(remaining, 0.1)):
                stream, name = key.fileobj, key.data
                if name == "stdin":
                    try:
                        position += os.write(stream.fileno(), payload[position : position + 65536])
                    except BrokenPipeError:
                        position = len(payload)
                    if position == len(payload):
                        selector.unregister(stream)
                        stream.close()
                    continue
                chunk = os.read(stream.fileno(), 65536)
                if not chunk:
                    selector.unregister(stream)
                    stream.close()
                    continue
                buffers[name].extend(chunk)
                if len(buffers[name]) > limit:
                    raise _CandidateLimit("Candidate exceeded bounded output limit")
    process.wait(timeout=max(0.01, deadline - time.monotonic()))
    return bytes(buffers["stdout"]), bytes(buffers["stderr"])


def _json_value(output: bytes):
    value = json.loads(output)
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > 64 or isinstance(item, float) and not math.isfinite(item):
            raise ValueError("Candidate JSON exceeds protocol depth or contains non-finite numbers")
        if isinstance(item, dict):
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
    return value


@dataclass(frozen=True)
class ContainerOwnership:
    """Caller-owned container namespace and persisted identity contract."""

    namespace: str
    label: str
    identity_schema: str

    def __post_init__(self):
        if not isinstance(self.namespace, str) or not re.fullmatch(
            r"[a-z][a-z0-9-]*", self.namespace
        ):
            raise ValueError("Container namespace must be a lowercase identifier")
        if not isinstance(self.label, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]*", self.label
        ):
            raise ValueError("Container ownership label must be an explicit identifier")
        if not isinstance(self.identity_schema, str) or not self.identity_schema.strip():
            raise ValueError("Container identity schema must be explicit")

    def validate_owner(self, owner: str) -> None:
        if not isinstance(owner, str) or not re.fullmatch(
            re.escape(self.namespace) + r"-[a-z]+-[0-9a-f]{32}", owner
        ):
            raise ValueError("Invalid container owner")


class DockerPythonRunner:
    def __init__(self, config: ContainerProgramConfig, *, ownership: ContainerOwnership):
        self.config = config
        self.ownership = ownership
        self.client = _client(config)
        self._runtime = None

    @property
    def identity(self):
        return {
            "schema": self.ownership.identity_schema,
            **asdict(self.config),
            "network": "none",
            "root_filesystem": "read-only",
            "user": "65534:65534",
            "capabilities": "drop-all",
            "no_new_privileges": True,
            "host_mounts": [],
            "output_protocol": "bounded-untrusted-json",
            "runner_sha256": hashlib.sha256(_FUNCTION_RUNNER.encode()).hexdigest(),
        }

    def create_command(self, name: str, owner: str):
        config = self.config
        return [
            *self.client,
            "create",
            "--name",
            name,
            "--label",
            f"{self.ownership.label}={owner}",
            "--interactive",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "65534:65534",
            "--pids-limit",
            str(config.pids),
            "--cpus",
            str(config.cpus),
            "--memory",
            f"{config.memory_mb}m",
            "--memory-swap",
            f"{config.memory_mb}m",
            "--log-driver",
            "none",
            "--tmpfs",
            f"/tmp:rw,noexec,nosuid,nodev,size={config.tmpfs_mb}m,mode=1777",
            "--workdir",
            "/tmp",
            "--env",
            "HOME=/tmp",
            "--env",
            "OMP_NUM_THREADS=1",
            "--env",
            "OPENBLAS_NUM_THREADS=1",
            "--entrypoint",
            "python",
            config.image,
            "-I",
            "-B",
            "-c",
            _FUNCTION_RUNNER,
        ]

    def cleanup_owner(self, owner: str):
        self.ownership.validate_owner(owner)
        ids = _control(
            [
                *self.client,
                "container",
                "ls",
                "--all",
                "--no-trunc",
                "--filter",
                f"label={self.ownership.label}={owner}",
                "--format",
                "{{.ID}}",
            ]
        ).splitlines()
        for container in ids:
            if not _CONTAINER_ID.fullmatch(container):
                raise ContainerRuntimeError("Docker returned an invalid owned container ID")
            _control([*self.client, "rm", "--force", "--volumes", container])

    def _validate_created(self, container: str, owner: str):
        data = json.loads(_control([*self.client, "inspect", container]))[0]
        host, config = data["HostConfig"], data["Config"]
        constraints = (
            data["Image"] == self.config.image,
            host["NetworkMode"] == "none",
            host["ReadonlyRootfs"] is True,
            "ALL" in host.get("CapDrop", []),
            any(
                value.split("=", 1)[0] == "no-new-privileges"
                for value in host.get("SecurityOpt", [])
            ),
            not host.get("Privileged"),
            not host.get("Binds"),
            not host.get("Devices"),
            host.get("PidMode", "") != "host",
            host.get("IpcMode", "") != "host",
            host["Memory"] == self.config.memory_mb * 1024 * 1024,
            host["MemorySwap"] == self.config.memory_mb * 1024 * 1024,
            host["NanoCpus"] == round(self.config.cpus * 1_000_000_000),
            host["PidsLimit"] == self.config.pids,
            config["User"] == "65534:65534",
            config["Labels"][self.ownership.label] == owner,
            all(
                mount["Type"] == "tmpfs" and mount["Destination"] == "/tmp"
                for mount in data.get("Mounts", [])
            ),
            set(host.get("Tmpfs", {})) == {"/tmp"},
        )
        if not all(constraints):
            raise ContainerRuntimeError("Docker did not apply the required container restrictions")

    def preflight(self, *, owner=None):
        if self._runtime is not None:
            return dict(self._runtime)
        info = json.loads(_control([*self.client, "info", "--format", "{{json .}}"]))
        required = ("MemoryLimit", "SwapLimit", "CpuCfsPeriod", "CpuCfsQuota", "PidsLimit")
        # v1 nesting can advertise flags without delegating controllers. v1 is
        # intentionally unsupported until an equally strict probe is implemented.
        if (
            str(info.get("CgroupVersion")) != "2"
            or info.get("CgroupDriver") in (None, "", "none")
            or any(info.get(name) is not True for name in required)
        ):
            raise ContainerRuntimeError(
                "Container host must enforce cgroup v2 CPU/memory/swap/PID limits"
            )
        image = json.loads(_control([*self.client, "image", "inspect", self.config.image]))[0]
        if image["Id"] != self.config.image or image["Config"].get("Volumes"):
            raise ContainerRuntimeError("Image identity changed or image declares writable volumes")
        actual_owner = owner or f"{self.ownership.namespace}-probe-" + uuid.uuid4().hex
        probe = self._run(_RESOURCE_PROBE, function="probe", owner=actual_owner)
        if probe.candidate_error or not isinstance(probe.value, dict):
            raise ContainerRuntimeError("Container resource probe did not complete")
        try:
            memory = int(probe.value["memory.max"])
            swap = int(probe.value["memory.swap.max"])
            pids = int(probe.value["pids.max"])
            quota, period = map(int, probe.value["cpu.max"].split())
        except (KeyError, TypeError, ValueError) as exc:
            raise ContainerRuntimeError("Container kernel limits are missing or unlimited") from exc
        if (
            memory != self.config.memory_mb * 1024 * 1024
            or swap != 0
            or pids != self.config.pids
            or quota <= 0
            or period <= 0
            or not math.isclose(quota / period, self.config.cpus, rel_tol=1e-6)
        ):
            raise ContainerRuntimeError("Container kernel limits differ from the declared limits")
        if (
            probe.value.get("uid") != 65534
            or not _network_isolated(probe.value)
            or int(probe.value.get("privileges", {}).get("CapEff", "1"), 16) != 0
            or probe.value.get("privileges", {}).get("NoNewPrivs") != "1"
            or probe.value.get("privileges", {}).get("Seccomp") != "2"
            or "ro" not in probe.value.get("mounts", {}).get("/", [])
            or not {"nosuid", "nodev", "noexec"}
            <= set(probe.value.get("mounts", {}).get("/tmp", []))
        ):
            raise ContainerRuntimeError(
                "Container kernel isolation differs from the declared policy"
            )
        tmpfs_sizes = [
            option[5:] for option in probe.value["mounts"]["/tmp"] if option.startswith("size=")
        ]
        try:
            size = tmpfs_sizes[0]
            multiplier = {"k": 1024, "m": 1024**2, "g": 1024**3}.get(size[-1].lower(), 1)
            size_bytes = int(size[:-1] if multiplier != 1 else size) * multiplier
        except (IndexError, ValueError) as exc:
            raise ContainerRuntimeError(
                "Container scratch filesystem has no verifiable size limit"
            ) from exc
        if len(tmpfs_sizes) != 1 or size_bytes != self.config.tmpfs_mb * 1024 * 1024:
            raise ContainerRuntimeError("Container scratch size differs from its declared limit")
        self._runtime = {
            "image": self.config.image,
            "server_version": info.get("ServerVersion"),
            "cgroup_version": "2",
            "cgroup_driver": info["CgroupDriver"],
            "kernel_limits": {
                name: probe.value[name]
                for name in ("memory.max", "memory.swap.max", "pids.max", "cpu.max")
            },
            "kernel_isolation": {
                name: probe.value[name]
                for name in (
                    "uid",
                    "interfaces",
                    "interface_flags",
                    "route_interfaces",
                    "privileges",
                    "mounts",
                )
            },
            "dependencies": probe.value["dependencies"],
            "runner_sha256": self.identity["runner_sha256"],
        }
        return dict(self._runtime)

    def run(self, source: str, *, function: str, owner=None) -> ContainerProgramResult:
        actual_owner = owner or f"{self.ownership.namespace}-run-" + uuid.uuid4().hex
        self.preflight(owner=actual_owner)
        return self._run(source, function=function, owner=actual_owner)

    def _run(self, source: str, *, function: str, owner: str) -> ContainerProgramResult:
        self.ownership.validate_owner(owner)
        if not isinstance(source, str) or not source.strip() or len(source.encode()) > 1_000_000:
            raise ValueError("Candidate source must contain between 1 and 1000000 UTF-8 bytes")
        if not isinstance(function, str) or not function.isidentifier() or function.startswith("_"):
            raise ValueError("Candidate entrypoint must be a public Python identifier")
        payload = json.dumps({"source": source, "function": function}).encode()
        started = time.monotonic()
        name = f"{self.ownership.namespace}-program-" + uuid.uuid4().hex
        process = None
        candidate_error = None
        stdout = b""
        stderr = b""
        try:
            container = _control(self.create_command(name, owner))
            if not _CONTAINER_ID.fullmatch(container):
                raise ContainerRuntimeError("Docker create did not return one container ID")
            self._validate_created(container, owner)
            process = subprocess.Popen(
                [*self.client, "start", "--attach", "--interactive", container],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=_environment(),
            )
            try:
                stdout, stderr = _exchange(
                    process, payload, self.config.timeout_seconds, self.config.output_bytes
                )
            except (_CandidateLimit, subprocess.TimeoutExpired) as exc:
                candidate_error = (
                    str(exc) if isinstance(exc, _CandidateLimit) else "Candidate timeout"
                )
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
            state = json.loads(
                _control([*self.client, "inspect", "--format", "{{json .State}}", container])
            )
            if not state.get("StartedAt") or state["StartedAt"].startswith("0001-"):
                raise ContainerRuntimeError("Candidate container never started")
            if candidate_error is None:
                if state.get("OOMKilled"):
                    candidate_error = "Candidate exceeded container memory limit"
                elif state.get("Running") or state.get("Error"):
                    raise ContainerRuntimeError(
                        "Candidate container has no successful terminal state"
                    )
                elif process.returncode != 0 and state.get("ExitCode") == 0:
                    raise ContainerRuntimeError(
                        "Docker attach failed despite successful candidate exit"
                    )
                elif state.get("ExitCode") != 0:
                    candidate_error = f"Candidate process exited with code {state.get('ExitCode')}"
                    if stderr:
                        candidate_error += "\n" + stderr[-8192:].decode("utf-8", errors="replace")
            value = None
            if candidate_error is None:
                try:
                    value = _json_value(stdout)
                except (ValueError, UnicodeDecodeError, RecursionError):
                    candidate_error = "Candidate did not return one valid JSON value"
            return ContainerProgramResult(
                value,
                candidate_error,
                container,
                self.config.image,
                time.monotonic() - started,
                len(stderr) > 8192,
            )
        finally:
            if process is not None:
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
            # Failure to remove a container is infrastructure failure, not a
            # usable result. A known owned ID is the only deletion target.
            self.cleanup_owner(owner)


# The namespace runtime uses the same data-only function protocol and bounded
# pipe exchange without adopting Docker's launch or isolation policy.
FUNCTION_RUNNER_SOURCE = _FUNCTION_RUNNER
OutputLimitError = _CandidateLimit
exchange_bounded = _exchange
parse_json_value = _json_value
