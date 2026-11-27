"""Offline adversarial contract tests; live container probes are separate evidence."""

import io
import json
import subprocess
import sys

import pytest

from alphacore import containers as module

IMAGE = "sha256:" + "a" * 64
CONTAINER = "b" * 64
OWNER = "fixture-eval-" + "c" * 32
OWNERSHIP = module.ContainerOwnership(
    "fixture", "org.fixture.container-owner", "fixture.container.v1"
)


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.setattr(module.shutil, "which", lambda _: "/trusted/docker")
    return module.DockerPythonRunner(module.ContainerProgramConfig(IMAGE), ownership=OWNERSHIP)


def probe_value():
    return {
        "memory.max": str(512 * 1024**2),
        "memory.swap.max": "0",
        "pids.max": "64",
        "cpu.max": "100000 100000",
        "uid": 65534,
        "interfaces": ["lo"],
        "interface_flags": {"lo": 9},
        "route_interfaces": {"ipv4": [], "ipv6": ["lo"]},
        "privileges": {"CapEff": "0000000000000000", "NoNewPrivs": "1", "Seccomp": "2"},
        "mounts": {"/": ["ro"], "/tmp": ["rw", "nosuid", "nodev", "noexec", "size=65536k"]},
        "dependencies": {"python": "3.12.1", "numpy": "2.5.3", "scipy": "1.18.1"},
    }


def daemon_info():
    return {
        "CgroupVersion": "2",
        "CgroupDriver": "systemd",
        "ServerVersion": "28.4.0",
        "MemoryLimit": True,
        "SwapLimit": True,
        "CpuCfsPeriod": True,
        "CpuCfsQuota": True,
        "PidsLimit": True,
    }


def test_launch_has_no_host_mounts_credentials_or_ambient_context(runner, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-leak")
    monkeypatch.setenv("DOCKER_HOST", "tcp://unsafe.invalid")
    command = runner.create_command("fixture-program-" + "d" * 32, OWNER)
    assert command[command.index("--network") + 1] == "none"
    assert command[command.index("--cap-drop") + 1] == "ALL"
    assert command[command.index("--user") + 1] == "65534:65534"
    assert command[command.index("--memory") + 1] == "512m"
    assert command[command.index("--memory-swap") + 1] == "512m"
    assert "--read-only" in command and "no-new-privileges" in command
    assert not {"--mount", "--volume", "-v", "--privileged"}.intersection(command)
    assert IMAGE in command
    assert "must-not-leak" not in str(command) + str(module._environment())
    assert "DOCKER_HOST" not in module._environment()
    compile(module._FUNCTION_RUNNER, "container-function-runner", "exec")
    compile(module._RESOURCE_PROBE, "container-resource-probe", "exec")


@pytest.mark.parametrize(
    "change",
    [
        {"CgroupVersion": "1"},
        {"CgroupDriver": "none"},
        {"MemoryLimit": False},
        {"PidsLimit": False},
        {"CpuCfsQuota": False},
        {"SwapLimit": False},
    ],
)
def test_unsupported_daemon_fails_before_candidate_or_probe(runner, monkeypatch, change):
    monkeypatch.setattr(module, "_control", lambda _: json.dumps({**daemon_info(), **change}))
    monkeypatch.setattr(runner, "_run", lambda *a, **k: pytest.fail("Must not execute source"))
    with pytest.raises(module.ContainerRuntimeError, match="cgroup v2"):
        runner.preflight()


def configure_probe(runner, monkeypatch, value, *, volumes=None):
    def control(command, **kwargs):
        if "info" in command:
            return json.dumps(daemon_info())
        return json.dumps([{"Id": IMAGE, "Config": {"Volumes": volumes}}])

    monkeypatch.setattr(module, "_control", control)
    calls = []

    def run(source, **kwargs):
        calls.append(source)
        return module.ContainerProgramResult(value, None, CONTAINER, IMAGE, 0.1)

    monkeypatch.setattr(runner, "_run", run)
    return calls


@pytest.mark.parametrize(
    "field,value",
    [
        ("memory.max", "max"),
        ("memory.max", "123"),
        ("memory.swap.max", "max"),
        ("pids.max", "max"),
        ("cpu.max", "max 100000"),
        ("cpu.max", "200000 100000"),
        ("uid", 0),
        ("interfaces", ["eth0", "lo"]),
        ("privileges", {"CapEff": "1", "NoNewPrivs": "1", "Seccomp": "2"}),
        ("mounts", {"/": ["rw"], "/tmp": ["nosuid", "nodev", "noexec"]}),
    ],
)
def test_declared_flags_do_not_replace_actual_kernel_proof(runner, monkeypatch, field, value):
    configure_probe(runner, monkeypatch, {**probe_value(), field: value})
    with pytest.raises(module.ContainerRuntimeError):
        runner.preflight()


def test_image_declared_volume_rejected_before_probe(runner, monkeypatch):
    calls = configure_probe(runner, monkeypatch, probe_value(), volumes={"/data": {}})
    with pytest.raises(module.ContainerRuntimeError, match="writable volumes"):
        runner.preflight()
    assert calls == []


def test_successful_preflight_records_actual_versions_and_limits(runner, monkeypatch):
    calls = configure_probe(runner, monkeypatch, probe_value())
    identity = runner.preflight()
    assert identity["kernel_limits"]["pids.max"] == "64"
    assert identity["dependencies"]["numpy"] == "2.5.3"
    assert identity["runner_sha256"] == runner.identity["runner_sha256"]
    assert calls == [module._RESOURCE_PROBE]
    assert runner.preflight() == identity
    assert len(calls) == 1


def test_dormant_kernel_tunnel_interfaces_without_routes_are_offline(runner, monkeypatch):
    probe = probe_value()
    probe["interfaces"] = ["gre0", "lo"]
    probe["interface_flags"] = {"gre0": 128, "lo": 9}
    configure_probe(runner, monkeypatch, probe)
    assert runner.preflight()["kernel_isolation"]["interface_flags"]["gre0"] == 128


@pytest.mark.parametrize(
    "change",
    [
        {"interface_flags": {"gre0": 129, "lo": 9}},
        {"interface_flags": {"gre0": "down", "lo": 9}},
        {"interface_flags": {"lo": 9}},
        {"route_interfaces": {"ipv4": ["gre0"], "ipv6": ["lo"]}},
        {"route_interfaces": {"ipv4": [], "ipv6": ["gre0"]}},
        {"route_interfaces": {"ipv4": [], "ipv6": "lo"}},
        {"route_interfaces": {"ipv4": []}},
        {"route_interfaces": None},
    ],
)
def test_up_interfaces_routes_and_malformed_network_evidence_fail_closed(
    runner, monkeypatch, change
):
    probe = {
        **probe_value(),
        "interfaces": ["gre0", "lo"],
        "interface_flags": {"gre0": 128, "lo": 9},
        **change,
    }
    configure_probe(runner, monkeypatch, probe)
    with pytest.raises(module.ContainerRuntimeError, match="kernel isolation"):
        runner.preflight()


@pytest.mark.parametrize("mutation", ["none", "mount", "memory", "cpu", "pids"])
def test_actual_created_container_restrictions_are_verified(runner, monkeypatch, mutation):
    data = {
        "Image": IMAGE,
        "Config": {"User": "65534:65534", "Labels": {OWNERSHIP.label: OWNER}},
        "Mounts": [],
        "HostConfig": {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges"],
            "Memory": 512 * 1024**2,
            "MemorySwap": 512 * 1024**2,
            "NanoCpus": 1_000_000_000,
            "PidsLimit": 64,
            "Tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=64m"},
        },
    }
    if mutation == "mount":
        data["Mounts"] = [{"Type": "volume", "Destination": "/data", "RW": True}]
    elif mutation in {"memory", "cpu", "pids"}:
        field = {"memory": "Memory", "cpu": "NanoCpus", "pids": "PidsLimit"}[mutation]
        data["HostConfig"][field] = 0
    monkeypatch.setattr(module, "_control", lambda _: json.dumps([data]))
    if mutation == "none":
        runner._validate_created(CONTAINER, OWNER)
    else:
        with pytest.raises(module.ContainerRuntimeError, match="required container restrictions"):
            runner._validate_created(CONTAINER, OWNER)


class ClientProcess:
    def __init__(self, returncode=0):
        self.returncode = returncode
        self.stdin, self.stdout, self.stderr = io.BytesIO(), io.BytesIO(), io.BytesIO()

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9

    def wait(self, **kwargs):
        return self.returncode


def install_candidate_client(monkeypatch, runner, *, output=b"[1,2,3]", state=None, client_rc=0):
    commands = []
    state = state or {"StartedAt": "2026-09-28T00:00:00Z", "ExitCode": 0, "Running": False}

    def control(command, **kwargs):
        commands.append(command)
        if "create" in command:
            return CONTAINER
        if "inspect" in command:
            return json.dumps(state)
        if "ls" in command:
            return CONTAINER
        return ""

    monkeypatch.setattr(module, "_control", control)
    monkeypatch.setattr(runner, "_validate_created", lambda *args: None)
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **k: ClientProcess(client_rc))
    monkeypatch.setattr(module, "_exchange", lambda *a: (output, b""))
    return commands


def test_candidate_output_is_data_and_cleanup_uses_owned_container(runner, monkeypatch):
    commands = install_candidate_client(monkeypatch, runner)
    result = runner._run("def f(): return [1,2,3]", function="f", owner=OWNER)
    assert result.value == [1, 2, 3]
    assert result.candidate_error is None
    assert commands[-1][-4:] == ["rm", "--force", "--volumes", CONTAINER]


@pytest.mark.parametrize(
    "output", [b"not-json", b"[" * 3000 + b"]" * 3000], ids=["malformed", "too-deep"]
)
def test_malformed_or_deep_json_is_candidate_failure(runner, monkeypatch, output):
    commands = install_candidate_client(monkeypatch, runner, output=output)
    result = runner._run("def f(): pass", function="f", owner=OWNER)
    assert result.candidate_error == "Candidate did not return one valid JSON value"
    assert "rm" in commands[-1]


def test_attach_failure_is_not_a_zero_reward(runner, monkeypatch):
    commands = install_candidate_client(monkeypatch, runner, output=b"", client_rc=1)
    with pytest.raises(module.ContainerRuntimeError, match="attach failed"):
        runner._run("def f(): pass", function="f", owner=OWNER)
    assert "rm" in commands[-1]


def test_creation_ambiguity_still_reconciles_owned_label(runner, monkeypatch):
    commands = []

    def control(command, **kwargs):
        commands.append(command)
        if "create" in command:
            raise module.ContainerRuntimeError("create response lost")
        return CONTAINER if "ls" in command else ""

    monkeypatch.setattr(module, "_control", control)
    with pytest.raises(module.ContainerRuntimeError, match="create response lost"):
        runner._run("def f(): pass", function="f", owner=OWNER)
    assert any(f"label={OWNERSHIP.label}={OWNER}" in command for command in commands)
    assert commands[-1][-4:] == ["rm", "--force", "--volumes", CONTAINER]


def test_timeout_removes_candidate_container(runner, monkeypatch):
    commands = install_candidate_client(monkeypatch, runner)

    def timeout(*args):
        raise module._CandidateLimit("Candidate exceeded container wall-time limit")

    monkeypatch.setattr(module, "_exchange", timeout)
    result = runner._run("def f(): pass", function="f", owner=OWNER)
    assert "wall-time" in result.candidate_error
    assert "rm" in commands[-1]


def test_candidate_stderr_is_bounded_and_marked(runner, monkeypatch):
    install_candidate_client(
        monkeypatch,
        runner,
        state={
            "StartedAt": "2026-09-28T00:00:00Z",
            "ExitCode": 1,
            "Running": False,
        },
        client_rc=1,
    )
    monkeypatch.setattr(
        module, "_exchange", lambda *a: (b"", b"x" * 9000 + b"TypeError: invalid shape")
    )
    result = runner._run("def f(): pass", function="f", owner=OWNER)
    assert "TypeError: invalid shape" in result.candidate_error
    assert result.stderr_truncated and len(result.candidate_error) < 8300


def test_output_reader_bounds_actual_bytes():
    process = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read(); print('x'*10000)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        with pytest.raises(module._CandidateLimit, match="output limit"):
            module._exchange(process, b"{}", timeout=5, limit=512)
    finally:
        process.kill()
        process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()


def test_owner_namespace_and_identity_are_explicit_and_isolated(monkeypatch):
    monkeypatch.setattr(module.shutil, "which", lambda _: "/trusted/docker")
    one = module.ContainerOwnership("first", "org.first.owner", "first.runtime.v1")
    two = module.ContainerOwnership("second", "org.second.owner", "second.runtime.v1")
    runner = module.DockerPythonRunner(module.ContainerProgramConfig(IMAGE), ownership=one)
    assert runner.identity["schema"] == "first.runtime.v1"
    owner = "first-eval-" + "a" * 32
    command = runner.create_command("first-program-" + "b" * 32, owner)
    assert "org.first.owner=" + owner in command
    with pytest.raises(ValueError, match="Invalid container owner"):
        two.validate_owner(owner)
    with pytest.raises(ValueError, match="Invalid container owner"):
        runner.cleanup_owner("second-eval-" + "a" * 32)


@pytest.mark.parametrize("namespace", ["", "../unsafe", "owner\n", "Owner", None])
def test_invalid_container_namespace_is_rejected(namespace):
    with pytest.raises(ValueError, match="namespace"):
        module.ContainerOwnership(namespace, "org.fixture.owner", "fixture.v1")
