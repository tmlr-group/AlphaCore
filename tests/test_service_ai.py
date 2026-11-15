"""Beta admission is explicit, credential-free and bounded before service effects."""

import copy
import json
import tarfile
from importlib.resources import files

import pytest

from alphacore.services._langfuse_ai import GATEWAY_IMAGE, service_images
from alphacore.services._langfuse_config import environment, new_secrets
from alphacore.services.langfuse import LangfuseProfile


class NoCommands:
    def __getattr__(self, name):
        raise AssertionError(f"No service command admitted: {name}")


@pytest.fixture
def ai():
    return {
        "schema": "alphacore.langfuse-ai.v1",
        "allowed_hosts": ["127.0.0.1"],
        "private_ips": ["127.0.0.1"],
        "halo": {
            "model": "constructed-model",
            "base_url": "http://127.0.0.1:19411/v1",
            "credential_ref": "LOCAL_HALO_KEY",
        },
        "gateway": {
            "port": 19331,
            "service_key_ref": "LOCAL_GATEWAY_SERVICE",
            "jwt_private_key_ref": "LOCAL_GATEWAY_SIGNING",
        },
    }


def test_explicit_ai_preparation_is_cold_and_copies_only_references(tmp_path, ai, monkeypatch):
    profile = LangfuseProfile(tmp_path / "profile", cli=NoCommands())
    result = profile.initialize(ai_profile=ai)
    config = profile.config()
    assert config["schema"] == "alphacore.langfuse-profile.v2"
    assert config["halo"] and config["gateway"] and not config["autostart"]
    ai["halo"]["model"] = "changed-after-prepare"
    assert profile.config()["ai"]["halo"]["model"] == "constructed-model"
    assert service_images(config)["gateway"] == GATEWAY_IMAGE
    assert len(service_images(config)) == 7
    assert set(profile.directory.iterdir()) == {
        profile.directory / "secrets.json",
        profile.directory / "profile.json",
    }
    monkeypatch.setenv("LOCAL_HALO_KEY", "private-halo-sentinel")
    monkeypatch.setenv("LOCAL_GATEWAY_SERVICE", "private-service-sentinel")
    # Framing check only; cryptographic validation belongs to the actual web startup.
    monkeypatch.setenv(
        "LOCAL_GATEWAY_SIGNING", "-----BEGIN PRIVATE KEY-----\nYWJj\n-----END PRIVATE KEY-----\n"
    )
    configured = environment(config, new_secrets())
    for role in ("web", "worker"):
        assert configured[role]["LANGFUSE_AI_API_KEY"] == "private-halo-sentinel"
        assert configured[role]["LANGFUSE_IN_APP_AGENT_ENABLED"] == "true"
        assert "SANDBOX_PROVIDER" not in " ".join(configured[role])
        assert configured[role]["LANGFUSE_LLM_CONNECTION_ALLOWED_HOSTS"] == "127.0.0.1"
    assert configured["gateway"]["LANGFUSE_AI_GATEWAY_SERVICE_KEY"] == "private-service-sentinel"
    assert "DATABASE_URL" not in configured["gateway"]
    assert "LANGFUSE_AI_API_KEY" not in configured["gateway"]
    internal_host = profile._name(config, "pod")
    assert configured["gateway"]["LANGFUSE_AI_GATEWAY_WEB_URL"] == f"http://{internal_host}:3000"
    assert configured["worker"]["LANGFUSE_MCP_BASE_URL"] == f"http://{internal_host}:3000"
    assert configured["web"]["LANGFUSE_MCP_ALLOWED_HOSTS"] == internal_host
    assert "\n" not in configured["web"]["LANGFUSE_AI_GATEWAY_JWT_PRIVATE_KEY"]
    profile._files(config)
    assert (profile.directory / "gateway.env").stat().st_mode & 0o777 == 0o600
    public = json.dumps({"result": result, "config": config})
    assert "private-halo-sentinel" not in public and "private-service-sentinel" not in public


@pytest.mark.parametrize(
    "path,value",
    [
        (("halo", "base_url"), "http://unadmitted.invalid/v1"),
        (("halo", "base_url"), "http://127.0.0.1/v1\nINJECT=value"),
        (("halo", "credential_ref"), "literal-secret"),
        (("halo", "model"), "model\r\n"),
        (("gateway", "port"), 3000),
        (("gateway", "port"), True),
        (("gateway", "service_key_ref"), "LOCAL_GATEWAY_SIGNING"),
        (("private_ips",), ["0.0.0.0"]),
        (("private_ips",), ["8.8.8.8"]),
        (("allowed_hosts",), [["invalid"]]),
        (("allowed_hosts",), ["*"]),
        (("schema",), "unknown"),
    ],
)
def test_ai_rejects_unadmitted_inputs_before_directory_or_service(tmp_path, ai, path, value):
    changed = copy.deepcopy(ai)
    node = changed
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(ValueError):
        LangfuseProfile(tmp_path / "profile", cli=NoCommands()).initialize(ai_profile=changed)
    assert not (tmp_path / "profile").exists()


def test_missing_or_multiline_ai_secret_fails_before_any_podman_call(tmp_path, ai, monkeypatch):
    profile = LangfuseProfile(tmp_path / "profile", cli=NoCommands())
    profile.initialize(ai_profile=ai)
    with pytest.raises(ValueError, match="credential"):
        profile.start(pull=True)
    monkeypatch.setenv("LOCAL_HALO_KEY", "secret\nINJECTED=value")
    with pytest.raises(ValueError, match="delimiters"):
        profile.start()
    assert not (profile.directory / "web.env").exists()


def test_old_release_and_implicit_flag_activation_are_rejected(tmp_path, ai):
    lock = json.loads(files("alphacore.services").joinpath("langfuse-images.json").read_text())
    lock["release"] = "4.76.0"
    with pytest.raises(ValueError, match="4.80.0"):
        LangfuseProfile(tmp_path / "old", cli=NoCommands()).initialize(lock, ai_profile=ai)
    profile = LangfuseProfile(tmp_path / "ordinary", cli=NoCommands())
    profile.initialize()
    path = profile.directory / "profile.json"
    config = json.loads(path.read_text())
    config["halo"] = True
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="flags"):
        profile.config()


def test_beta_snapshot_restore_requires_explicit_model_readmission(tmp_path, ai):
    from alphacore.execution.container_runtime.podman_cli import PodmanResult
    from alphacore.services._service_snapshot import file_digest
    from alphacore.storage import atomic_json

    original = LangfuseProfile(tmp_path / "snapshot", cli=NoCommands())
    original.initialize(ai_profile=ai)
    names = ["profile.json", "secrets.json"]
    for role in ("postgres", "redis", "clickhouse", "minio"):
        name = role + ".tar"
        with tarfile.open(original.directory / name, "w"):
            pass
        names.append(name)
    atomic_json(
        original.directory / "manifest.json",
        {
            "schema": "alphacore.service-snapshot.v1",
            "profile_id": original.config()["id"],
            "engine_cut": "all_service_writers_stopped",
            "native_cut": "not_included",
            "files": {name: file_digest(original.directory / name) for name in names},
        },
    )

    class ImportOnly(NoCommands):
        def rootless(self):
            return True

        def inspect_volume(self, name, *, check):
            return PodmanResult(("podman", "inspect", name), 1, "", "absent")

        def create_volume(self, name, *, labels):
            assert set(labels) == {"dev.alphacore.langfuse-profile"}

        def import_volume(self, name, path):
            assert path.endswith(".tar")

    restored = LangfuseProfile(tmp_path / "restored", cli=ImportOnly())
    receipt = restored.restore(original.directory)
    assert receipt["ai_requires_explicit_readmission"] and receipt["started"] is False
    assert not restored.config()["models"] and not restored.config()["halo"]
    assert not restored.config()["gateway"] and "ai" not in restored.config()
    admitted = LangfuseProfile(tmp_path / "readmitted", cli=ImportOnly())
    assert not admitted.restore(original.directory, ai_profile=ai)[
        "ai_requires_explicit_readmission"
    ]
    assert admitted.config()["ai"] == original.config()["ai"]
    assert not (admitted.directory / "web.env").exists()


@pytest.mark.parametrize(
    "returncode,body,ready",
    [
        (1, "", False),
        (0, '{"status":"OK","version":"4.80.0"}', True),
        (0, '{"status":"OK","version":"4.77.0"}', False),
        (0, "[]", False),
    ],
)
def test_gateway_configured_readiness_also_checks_web_transport(
    tmp_path, ai, monkeypatch, returncode, body, ready
):
    from alphacore.execution.container_runtime.podman_cli import PodmanResult
    from alphacore.services import _langfuse_health

    profile = LangfuseProfile(tmp_path / "profile", cli=NoCommands())
    profile.initialize(ai_profile=ai)
    config = profile.config()
    monkeypatch.setattr(_langfuse_health, "http_health", lambda *args: True)

    class Probe(NoCommands):
        def exec(self, identity, command, *, timeout, check):
            assert identity == "owned-gateway"
            assert command[-1] == f"http://{profile._name(config, 'pod')}:3000/api/public/health"
            assert timeout == 5 and check is False
            return PodmanResult(tuple(command), returncode, body, "")

    actual = _langfuse_health.readiness(
        Probe(), [{"role": "gateway", "id": "owned-gateway", "running": True}], config
    )
    assert actual["gateway"] is ready
