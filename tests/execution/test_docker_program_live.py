"""Explicit host acceptance against a caller-provided, already-present image."""

import os
import subprocess
import uuid

import pytest

from alphacore.containers import ContainerOwnership, ContainerProgramConfig, DockerPythonRunner


def test_real_container_limits_failures_and_owned_cleanup():
    image = os.environ.get("ALPHACORE_TEST_CONTAINER_IMAGE")
    if not image:
        pytest.skip("Set ALPHACORE_TEST_CONTAINER_IMAGE to an existing immutable image ID")
    docker = os.environ.get("ALPHACORE_TEST_DOCKER", "docker")
    host = os.environ.get("ALPHACORE_TEST_DOCKER_HOST")
    ownership = ContainerOwnership("coretest", "org.alphacore.test-owner", "test.container.v1")
    runner = DockerPythonRunner(
        ContainerProgramConfig(
            image,
            docker=docker,
            docker_host=host,
            cpus=0.5,
            memory_mb=64,
            pids=16,
            tmpfs_mb=8,
            output_bytes=4096,
            timeout_seconds=3,
        ),
        ownership=ownership,
    )
    owner = "coretest-live-" + uuid.uuid4().hex
    try:
        runtime = runner.preflight(owner=owner)
        assert runtime["kernel_limits"]["memory.max"] == str(64 * 1024**2)
        assert runtime["kernel_limits"]["pids.max"] == "16"
        isolation = runtime["kernel_isolation"]
        assert all(
            not flags & 1 for name, flags in isolation["interface_flags"].items() if name != "lo"
        )
        assert all(
            name == "lo" for routes in isolation["route_interfaces"].values() for name in routes
        )
        result = runner.run("def f(): return {'value': [1, 2, 3]}", function="f", owner=owner)
        assert result.candidate_error is None
        assert result.value == {"value": [1, 2, 3]}
        cases = [
            ("def f():\n while True: pass", "wall-time"),
            ("def f(): return 'x' * 10000", "output limit"),
            ("def f(): return bytearray(256 * 1024**2)", "memory limit"),
        ]
        for source, message in cases:
            result = runner.run(source, function="f", owner=owner)
            assert message in result.candidate_error
            assert result.value is None
    finally:
        runner.cleanup_owner(owner)
    remaining = subprocess.run(
        [
            *runner.client,
            "container",
            "ls",
            "--all",
            "--filter",
            f"label={ownership.label}={owner}",
            "--format",
            "{{.ID}}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert not remaining.stdout.strip()
