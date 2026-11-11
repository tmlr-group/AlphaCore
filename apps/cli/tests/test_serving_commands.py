"""Serving commands keep parsing cold and route explicit inputs to one owner."""

import importlib
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

MODULES = (
    "openpi_server",
    "robodojo_server",
    "sam3_server",
    "bio_mcp",
    "state_image",
    "robotics_containers",
)


@pytest.mark.parametrize("name", MODULES)
def test_help_never_imports_business_or_model_packages(name):
    code = """
import importlib.abc, sys
class Refuse(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = {'alphaapollo','alphadiana','alphahebe','torch','jax','numpy','mcp'}
        if fullname.split('.')[0] in blocked:
            raise AssertionError('Unexpected optional import: '+fullname)
sys.meta_path.insert(0, Refuse())
from importlib import import_module
import_module(sys.argv[1]).main(['--help'])
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, f"alphacore_cli.{name}"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout


def install_provider(monkeypatch, name, **operations):
    command = importlib.import_module(f"alphacore_cli.{name}")
    module = ModuleType(command.MODULE)
    module.SERVING_API_VERSION = 1
    for key, value in operations.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, command.MODULE, module)
    return command, module


def test_openpi_preserves_validation_before_serving(monkeypatch):
    calls = []
    command, module = install_provider(
        monkeypatch,
        "openpi_server",
        validate_serve_options=lambda **kw: calls.append(("validate", kw)),
        serve=lambda **kw: calls.append(("serve", kw)),
    )
    args = ["--checkpoint", "gs://public/model", "--checkpoint-identity", "revision-1"]
    assert command.main(args) == 0
    assert [kind for kind, _ in calls] == ["validate", "serve"]
    assert (
        calls[0][1]
        == calls[1][1]
        == {
            "checkpoint": "gs://public/model",
            "checkpoint_identity": "revision-1",
            "host": "127.0.0.1",
            "port": 8000,
        }
    )

    def refuse(**kwargs):
        raise ValueError("checkpoint rejected by provider")

    module.validate_serve_options = refuse
    with pytest.raises(SystemExit) as error:
        command.main(args)
    assert error.value.code == 2
    assert len(calls) == 2


def test_openpi_injected_validator_does_not_load_provider(monkeypatch):
    from alphacore_cli import openpi_server

    monkeypatch.setattr(openpi_server, "provider", lambda *a: pytest.fail("provider imported"))
    calls = []
    args = openpi_server.parse_args(
        ["--checkpoint", "model", "--checkpoint-identity", "id", "--port", "9000"],
        validate=lambda **kw: calls.append(kw),
    )
    assert calls == [vars(args)]
    assert args.port == 9000


@pytest.mark.parametrize("advance_args", [[], ["--policy-rng-advance", "304"]])
def test_openpi_explicit_policy_seed_reaches_validation_and_provider(monkeypatch, advance_args):
    calls = []
    command, _ = install_provider(
        monkeypatch,
        "openpi_server",
        validate_serve_options=lambda **kw: calls.append(("validate", kw)),
        serve=lambda **kw: calls.append(("serve", kw)),
    )
    assert (
        command.main(
            [
                "--checkpoint",
                "local",
                "--checkpoint-identity",
                "fixture",
                "--policy-seed",
                "7",
                *advance_args,
            ]
        )
        == 0
    )
    assert [kind for kind, _ in calls] == ["validate", "serve"]
    assert calls[0][1] == calls[1][1]
    assert calls[0][1]["policy_seed"] == 7
    assert calls[0][1].get("policy_rng_advance") == (304 if advance_args else None)


@pytest.mark.parametrize(
    ("name", "argv", "expected"),
    [
        (
            "robodojo_server",
            ["--checkpoint", "model", "--identity-output", "identity.json"],
            {
                "checkpoint": "model",
                "identity_output": Path("identity.json"),
                "host": "127.0.0.1",
                "port": 18830,
            },
        ),
        (
            "sam3_server",
            ["--model-path", "model", "--artifact-root", "artifacts", "--device", "cuda"],
            {
                "model_path": "model",
                "artifact_root": Path("artifacts"),
                "host": "127.0.0.1",
                "port": 8003,
                "device": "cuda",
            },
        ),
    ],
)
def test_server_routes_without_interpreting_model_policy(monkeypatch, name, argv, expected):
    calls = []
    command, _ = install_provider(monkeypatch, name, serve=lambda **kw: calls.append(kw))
    assert command.main(argv) == 0
    assert calls == [expected]


def test_robodojo_rejects_remote_binding_before_provider(monkeypatch):
    from alphacore_cli import robodojo_server

    monkeypatch.setattr(robodojo_server, "provider", lambda *a: pytest.fail("provider imported"))
    with pytest.raises(SystemExit) as error:
        robodojo_server.main(
            ["--checkpoint", "model", "--identity-output", "id", "--host", "0.0.0.0"]
        )
    assert error.value.code == 2


@pytest.mark.parametrize(
    "tools,expected", [(None, None), (" first, second, ", ("first", "second")), ("", ())]
)
def test_bio_catalog_defaults_and_admission_remain_in_provider(monkeypatch, tools, expected):
    calls = []
    command, _ = install_provider(
        monkeypatch, "bio_mcp", serve_bio_mcp=lambda **kw: calls.append(kw)
    )
    args = ["--factory", "example:build", "--config", "config.yaml", "--timeout-s", "3.5"]
    if tools is not None:
        args += ["--tools", tools]
    assert command.main(args) == 0
    assert calls == [
        {
            "factory": "example:build",
            "config": "config.yaml",
            "tool_ids": expected,
            "session_id": None,
            "timeout_s": 3.5,
            "max_tool_calls": None,
        }
    ]


def test_state_verification_prints_only_public_receipt(monkeypatch, capsys):
    calls = []

    def verify(**kwargs):
        calls.append(kwargs)
        return {"model_spec_digest": "digest", "private_path": "/private/model"}

    command, _ = install_provider(monkeypatch, "state_image", verify_state_image_identity=verify)
    assert command.main(["--identity", "id.json", "--mapping", "mapping.json"]) == 0
    assert calls == [
        {
            "identity_path": Path("id.json"),
            "mapping_path": Path("mapping.json"),
            "model_dir": Path("/models/state-model"),
        }
    ]
    assert json.loads(capsys.readouterr().out) == {
        "model_spec_digest": "digest",
        "status": "verified",
    }


def test_container_argv_is_an_explicit_request(monkeypatch):
    calls = []
    command, _ = install_provider(
        monkeypatch,
        "robotics_containers",
        environment_names=lambda: ("libero",),
        ContainerInvocation=lambda **kw: SimpleNamespace(**kw),
        validate_invocation=lambda request: None,
        execute_invocation=lambda request: calls.append(request) or 17,
    )
    assert (
        command.main(
            [
                "exec",
                "--env",
                "libero",
                "--root",
                "/workspace",
                "--gpu",
                "0",
                "--",
                "python",
                "-c",
                "print('a; b')",
            ]
        )
        == 17
    )
    assert len(calls) == 1
    assert calls[0].remainder == ("python", "-c", "print('a; b')")
    assert calls[0].engine == "podman"


def test_invalid_container_request_uses_provider_validation(monkeypatch, capsys):
    def refuse(request):
        assert request.runtime == "nvidia" and request.gpu is None
        raise ValueError("--runtime requires an explicit --gpu")

    command, _ = install_provider(
        monkeypatch,
        "robotics_containers",
        ContainerInvocation=lambda **kw: SimpleNamespace(**kw),
        validate_invocation=refuse,
        execute_invocation=lambda request: pytest.fail("executed"),
    )
    with pytest.raises(SystemExit) as error:
        command.main(["exec", "--env", "libero", "--root", "/workspace", "--runtime", "nvidia"])
    assert error.value.code == 2
    assert "--runtime requires an explicit --gpu" in capsys.readouterr().err


@pytest.mark.parametrize("version", [None, 1, 2])
def test_container_explicit_facade_needs_no_provider_import(monkeypatch, version):
    from alphacore_cli import robotics_containers as command

    monkeypatch.setattr(command, "provider", lambda *args: pytest.fail("imported provider"))
    operation = ModuleType("explicit_container_facade")
    operation.SERVING_API_VERSION = version
    calls = []
    operation.ContainerInvocation = lambda **kw: SimpleNamespace(**kw)
    operation.validate_invocation = lambda request: calls.append(("validate", request))
    operation.execute_invocation = lambda request: calls.append(("execute", request)) or 17
    argv = ["exec", "--env", "libero", "--root", "/workspace", "--", "python", "-V"]
    if version != 1:
        with pytest.raises(SystemExit) as error:
            command.main(argv, operation=operation)
        assert error.value.code == 2
        assert calls == []
    else:
        assert command.main(argv, operation=operation) == 17
        assert [stage for stage, _ in calls] == ["validate", "execute"]
        assert calls[0][1] is calls[1][1]
        assert calls[0][1].remainder == ("python", "-V")


def test_container_provider_errors_preserve_exit_status(monkeypatch, capsys):
    def fail(request):
        raise OSError("engine failed")

    command, _ = install_provider(
        monkeypatch,
        "robotics_containers",
        environment_names=lambda: ("libero",),
        ContainerInvocation=lambda **kw: SimpleNamespace(**kw),
        validate_invocation=lambda request: None,
        execute_invocation=fail,
    )
    assert command.main(["build", "--env", "libero", "--root", "/workspace"]) == 1
    assert "containers: engine failed" in capsys.readouterr().err


def test_wrong_provider_version_refuses_before_serving(monkeypatch):
    command, module = install_provider(
        monkeypatch, "robodojo_server", serve=lambda **kw: pytest.fail("served")
    )
    module.SERVING_API_VERSION = 2
    with pytest.raises(SystemExit) as error:
        command.main(["--checkpoint", "model", "--identity-output", "id"])
    assert error.value.code == 2


@pytest.mark.parametrize("name", ["openpi_server", "robodojo_server"])
def test_batch_options_reach_the_provider(monkeypatch, tmp_path, name):
    calls = []
    command, _ = install_provider(
        monkeypatch,
        name,
        validate_serve_options=lambda **kwargs: None,
        serve=lambda **kwargs: calls.append(kwargs),
    )
    args = ["--checkpoint", "/model"]
    if name == "openpi_server":
        args += ["--checkpoint-identity", "model-identity", "--benchmark", "robocasa"]
    else:
        args += ["--identity-output", str(tmp_path / "identity.json"), "--server-id", "test"]
    stats = tmp_path / "stats.json"
    args += [
        "--max-batch",
        "8",
        "--window-ms",
        "20",
        "--harness-port",
        "18100",
        "--max-pending",
        "64",
        "--request-timeout-s",
        "120",
        "--stats-output",
        str(stats),
    ]
    assert command.main(args) == 0
    assert len(calls) == 1
    received = calls[0]
    assert received["max_batch"] == 8
    assert received["window_ms"] == 20
    assert received["harness_port"] == 18100
    assert received["max_pending"] == 64
    assert received["request_timeout_s"] == 120
    assert received["stats_output"] == stats
    assert "fixed_batch" not in received and "rng_mode" not in received
