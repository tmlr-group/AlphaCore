"""Generic container mechanisms, without a running container or product import."""

import subprocess
import json

import pytest

from alphacore.execution.container_runtime.gpu import nvidia_cdi_args
from alphacore.execution.container_runtime.podman_cli import PodmanCLI, PodmanError
from alphacore.execution.container_runtime.podman_socket import (
    podman_socket_env,
    resolve_podman_docker_api_version,
)
from alphacore.execution.container_runtime.ports import parse_podman_port_output
from alphacore.execution.container_runtime.proxy_env import podman_proxy_env


def test_container_create_keeps_explicit_options_and_never_uses_shell():
    captured = []

    def run(argv, **kwargs):
        captured.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "owned-id\n", "")

    cli = PodmanCLI(binary="explicit-podman", runner=run, default_timeout=31)
    assert (
        cli.create(
            "org/image:tag",
            name="owned",
            command=["echo", "a;b"],
            env={"TOKEN": "secret", "VISIBLE": "value"},
            workdir="/work",
            ports={8000: "127.0.0.1:19641"},
            extra_args=["--label", "owner=fixture"],
        )
        == "owned-id"
    )
    argv, options = captured[0]
    assert argv == [
        "explicit-podman",
        "create",
        "--name",
        "owned",
        "--workdir",
        "/work",
        "--env",
        "TOKEN=secret",
        "--env",
        "VISIBLE=value",
        "-p",
        "127.0.0.1:19641:8000",
        "--label",
        "owner=fixture",
        "docker.io/org/image:tag",
        "echo",
        "a;b",
    ]
    assert options == dict(shell=False, capture_output=True, text=True, timeout=31, input=None)


def test_failure_redacts_argv_and_keeps_structured_result():
    def run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 23, "output", "refused")

    with pytest.raises(PodmanError) as caught:
        PodmanCLI(runner=run).run("org/image", env={"API_KEY": "secret"})
    assert "secret" not in str(caught.value)
    assert "API_KEY=<redacted>" in str(caught.value)
    assert caught.value.result.returncode == 23
    assert caught.value.result.stdout == "output"


def test_attached_execution_preserves_explicit_unbounded_wait():
    timeouts = []

    def run(argv, **kwargs):
        timeouts.append(kwargs["timeout"])
        return subprocess.CompletedProcess(argv, 0, "", "")

    cli = PodmanCLI(default_timeout=19, runner=run)
    cli.start_attached("owned", input_text="input", timeout=None)
    cli.stop("owned")
    assert timeouts == [None, 19]


def test_timeout_keeps_existing_error_contract():
    def run(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 3, output="partial")

    with pytest.raises(PodmanError) as caught:
        PodmanCLI(runner=run).version(timeout=3)
    assert caught.value.result.returncode == 124
    assert caught.value.result.stdout == "partial"


def test_ownership_filter_is_mandatory():
    def forbidden(*args, **kwargs):
        raise AssertionError("must not enumerate unowned containers")

    with pytest.raises(ValueError, match="ownership labels"):
        PodmanCLI(runner=forbidden).list_ids(labels={})


def test_ports_gpu_proxy_and_socket_are_generic(monkeypatch):
    port = parse_podman_port_output("8000/tcp -> 0.0.0.0:19641")[0]
    assert (port.container_port, port.host_port, port.api_base) == (
        8000,
        19641,
        "http://127.0.0.1:19641",
    )
    assert nvidia_cdi_args(["0", "1"]) == [
        "--device",
        "nvidia.com/gpu=0",
        "--device",
        "nvidia.com/gpu=1",
        "--security-opt",
        "label=disable",
    ]
    assert nvidia_cdi_args(None) == []
    proxy = podman_proxy_env(
        {"HTTPS_PROXY": "http://user:pass@127.0.0.1:8080", "UNRELATED": "ignored"}
    )
    assert proxy["HTTPS_PROXY"] == "http://user:pass@host.containers.internal:8080"
    assert "UNRELATED" not in proxy
    assert "host.containers.internal" in proxy["NO_PROXY"].split(",")
    assert podman_socket_env("/owned/podman.sock") == {"DOCKER_HOST": "unix:///owned/podman.sock"}
    monkeypatch.setenv("ALPHADIANA_PODMAN_DOCKER_API_VERSION", "product-policy")
    assert resolve_podman_docker_api_version() == "1.41"
    assert resolve_podman_docker_api_version("1.44") == "1.44"


def test_owned_image_commit_and_removal_preserve_legacy_command():
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs["timeout"]))
        return subprocess.CompletedProcess(
            argv, 0, json.dumps([{"Parent": ""}]) if argv[1] == "inspect" else "image-id\n", ""
        )

    runtime = PodmanCLI(runner=run)
    runtime.commit("container")
    runtime.commit("container", reference="localhost/owned:unique", timeout=41)
    runtime.remove_image("localhost/owned:unique")
    assert calls == [
        (["podman", "commit", "--pause=true", "container"], 600.0),
        (["podman", "commit", "--pause=true", "container", "localhost/owned:unique"], 41),
        (["podman", "inspect", "localhost/owned:unique"], 30.0),
        (["podman", "rmi", "localhost/owned:unique"], 30.0),
    ]


def test_image_removal_surfaces_failure_without_force():
    def run(argv, **kwargs):
        assert "--force" not in argv
        if argv[1] == "inspect":
            return subprocess.CompletedProcess(argv, 0, '[{"Parent":""}]', "")
        return subprocess.CompletedProcess(argv, 125, "", "image in use")

    with pytest.raises(PodmanError, match="image in use"):
        PodmanCLI(runner=run).remove_image("owned")


@pytest.mark.parametrize("failure", [False, True])
def test_explicit_image_removal_keeps_dangling_parent_and_releases_only_guard(failure):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[1] == "inspect":
            return subprocess.CompletedProcess(argv, 0, '[{"Parent":"parent-id"}]', "")
        if argv[1] == "rmi" and failure:
            return subprocess.CompletedProcess(argv, 125, "", "image in use")
        return subprocess.CompletedProcess(argv, 0, "", "")

    runtime = PodmanCLI(runner=run)
    if failure:
        with pytest.raises(PodmanError, match="image in use"):
            runtime.remove_image("owned-child")
    else:
        runtime.remove_image("owned-child")
    guard = calls[1][3]
    assert guard.startswith("localhost/alphacore-image-guard:")
    assert calls == [
        ["podman", "inspect", "owned-child"],
        ["podman", "tag", "parent-id", guard],
        ["podman", "rmi", "owned-child"],
        ["podman", "untag", "parent-id", guard],
    ]
