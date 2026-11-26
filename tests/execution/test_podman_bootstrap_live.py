"""Rootless Linux acceptance with an already-present image lacking /workspace."""

from __future__ import annotations

import os
import subprocess

import pytest

from alphacore.execution.sandbox.base import OutputChunk, SandboxProfile
from alphacore.execution.sandbox.podman import PodmanBackend


def test_hardened_sandbox_streams_with_tight_limits_and_cleans_up() -> None:
    image = os.environ.get("ALPHACORE_TEST_PODMAN_BOOTSTRAP_IMAGE")
    if not image:
        pytest.skip("Set ALPHACORE_TEST_PODMAN_BOOTSTRAP_IMAGE to a local immutable image")
    rootless = subprocess.check_output(
        ["podman", "info", "--format", "{{.Host.Security.Rootless}}"],
        text=True,
        timeout=15,
    )
    assert rootless.strip() == "true"

    memory_bytes = 128 * 1024**2
    profile = SandboxProfile(
        name="podman-bootstrap-live",
        kind="podman",
        image=image,
        memory_bytes=memory_bytes,
        cpus=0.5,
        max_processes=16,
        drop_all_capabilities=True,
        no_new_privileges=True,
    )
    chunks: list[OutputChunk] = []

    backend = PodmanBackend(profile=profile)
    try:
        result = backend.exec_stream(
            "set -e; "
            'test "$PWD" = /workspace; '
            f'test "$(cat /sys/fs/cgroup/memory.max)" = {memory_bytes}; '
            'test "$(cat /sys/fs/cgroup/pids.max)" = 16; '
            "read -r quota period < /sys/fs/cgroup/cpu.max; "
            'test "$((2 * quota))" = "$period"; '
            "grep -Eq '^CapEff:[[:space:]]+0+$' /proc/self/status; "
            "grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/self/status; "
            "printf 'stream out\\n' > probe.txt; cat probe.txt; printf 'stream err\\n' >&2",
            on_output=chunks.append,
        )
        assert result.exit_code == 0, result.stderr
        assert result.stdout == "stream out\n"
        assert result.stderr == "stream err\n"
        assert "".join(chunk.text for chunk in chunks if chunk.stream == "stdout") == result.stdout
        assert "".join(chunk.text for chunk in chunks if chunk.stream == "stderr") == result.stderr

        timed = backend.exec_with_timeout("sleep 15", timeout_seconds=2.0)
        assert timed.exit_code == 124, timed.stderr
        assert "command timed out" in timed.stderr
    finally:
        backend.release()
        remaining = subprocess.run(
            ["podman", "container", "exists", backend.container_name],
            capture_output=True,
            timeout=15,
        )
        assert remaining.returncode == 1, remaining.stderr
