"""Explicit service admission, private configuration and resource ownership."""

import io
import json
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from alphacore.execution.container_runtime.podman_cli import PodmanResult
from alphacore.services._langfuse_config import ROLES
from alphacore.services._langfuse_health import http_health
from alphacore.services.langfuse import LangfuseProfile
from alphacore.storage import LeaseBusyError, atomic_bytes


def lock():
    return {
        "schema": "alphacore.langfuse-images.v1",
        "release": "4.77.0",
        "images": {role: f"registry.invalid/{role}@sha256:" + "1" * 64 for role in ROLES},
    }


class NoCommands:
    def __getattr__(self, name):
        raise AssertionError(f"Preparation must not invoke Podman: {name}")


def test_preparation_is_cold_and_secret_files_are_private(tmp_path):
    root = tmp_path / "profile"
    profile = LangfuseProfile(root, cli=NoCommands())
    prepared = profile.initialize(lock())
    assert prepared["state"] == "prepared"
    assert profile.config()["autostart"] is False
    for name in ("profile.json", "secrets.json"):
        assert (root / name).stat().st_mode & 0o777 == 0o600
    assert root.stat().st_mode & 0o777 == 0o700
    profile._files(profile.config())
    secrets = json.loads((root / "secrets.json").read_text())
    assert all(value not in json.dumps(prepared) for value in secrets.values())
    web = (root / "web.env").read_text()
    assert "TELEMETRY_ENABLED=false" in web
    assert "LANGFUSE_AI_GATEWAY_ENABLED=false" in web
    assert secrets["secret_key"] in web
    assert all((root / f"{role}.env").stat().st_mode & 0o777 == 0o600 for role in ROLES)
    before = (root / "secrets.json").read_bytes()
    profile._files(profile.config())
    assert (root / "secrets.json").read_bytes() == before


def test_mutable_images_and_symlink_profiles_fail_before_creation(tmp_path):
    root = tmp_path / "profile"
    images = lock()
    images["images"]["web"] = "registry.invalid/web:latest"
    with pytest.raises(ValueError, match="immutable"):
        LangfuseProfile(root, cli=NoCommands()).initialize(images)
    assert not root.exists()
    outside = tmp_path / "outside"
    outside.mkdir()
    root.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic"):
        LangfuseProfile(root, cli=NoCommands())
    assert list(outside.iterdir()) == []


def test_foreign_resource_is_never_stopped(tmp_path):
    class Foreign(NoCommands):
        def inspect_container(self, name, *, check):
            return PodmanResult(
                ("podman", "inspect", name),
                0,
                json.dumps(
                    [{"Id": "foreign", "Config": {"Labels": {}}, "State": {"Running": True}}]
                ),
                "",
            )

    profile = LangfuseProfile(tmp_path / "profile", cli=Foreign())
    profile.initialize(lock())
    with pytest.raises(PermissionError, match="belong"):
        profile.stop()


def test_binary_private_publish_refuses_substituted_ancestors(tmp_path):
    path = tmp_path / "secret.env"
    path.write_bytes(b"old")
    path.chmod(0o666)
    atomic_bytes(path, b"binary\x00\xff")
    assert path.read_bytes() == b"binary\x00\xff"
    assert path.stat().st_mode & 0o777 == 0o600
    original = tmp_path / "original"
    original.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(original, target_is_directory=True)
    with pytest.raises((OSError, ValueError)):
        atomic_bytes(linked / "secret.env", b"must-not-publish")
    assert list(original.iterdir()) == []


def test_real_health_requires_valid_http_version_and_does_not_follow_redirects():
    paths = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            paths.append(self.path)
            if self.path == "/malformed":
                self.wfile.write(b"Service is still starting\r\n")
                return
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/unexpected")
                self.end_headers()
                return
            value = {"status": "OK", "version": "4.77.0"}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(value).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert http_health(server.server_port, "/healthy", "4.77.0")
        assert not http_health(server.server_port, "/healthy", "4.76.0")
        assert not http_health(server.server_port, "/redirect", "4.77.0")
        assert not http_health(server.server_port, "/malformed", "4.77.0")
        assert "/unexpected" not in paths
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_snapshot_rejects_escape_paths_and_links(tmp_path):
    from alphacore.services._service_snapshot import validate_archive

    for index, (name, link) in enumerate([("../escape", None), ("safe/link", "../../escape")]):
        path = tmp_path / f"bad-{index}.tar"
        with tarfile.open(path, "w") as archive:
            entry = tarfile.TarInfo(name)
            if link:
                entry.type, entry.linkname = tarfile.SYMTYPE, link
                archive.addfile(entry)
            else:
                entry.size = 4
                archive.addfile(entry, io.BytesIO(b"data"))
        with pytest.raises(ValueError, match="Unsafe|escapes"):
            validate_archive(path)


def test_incomplete_restore_and_missing_native_quiescence_fail_before_podman(tmp_path):
    from alphacore.storage import atomic_json

    profile = LangfuseProfile(tmp_path / "profile", cli=NoCommands())
    profile.initialize(lock())
    atomic_json(profile.directory / "restore.json", {"state": "importing"})
    with pytest.raises(ValueError, match="incomplete"):
        profile.start()
    with pytest.raises(ValueError, match="quiescence"):
        profile.backup(tmp_path / "backup", native_bundle=b"{}")
    assert not (tmp_path / "backup").exists()


def test_invalid_snapshot_never_creates_a_restore_destination(tmp_path):
    from alphacore.services._service_snapshot import file_digest

    source = tmp_path / "snapshot"
    source.mkdir()
    names = [
        "profile.json",
        "secrets.json",
        "postgres.tar",
        "redis.tar",
        "clickhouse.tar",
        "minio.tar",
    ]
    for name in names:
        (source / name).write_bytes(b"original")
    manifest = {
        "schema": "alphacore.service-snapshot.v1",
        "profile_id": "1" * 32,
        "engine_cut": "all_service_writers_stopped",
        "files": {name: file_digest(source / name) for name in names},
    }
    (source / "manifest.json").write_text(json.dumps(manifest))
    (source / "profile.json").write_bytes(b"changed")
    target = tmp_path / "restored"
    with pytest.raises(ValueError, match="digest"):
        LangfuseProfile(target, cli=NoCommands()).restore(source)
    assert not target.exists()


@pytest.fixture
def stopped_snapshot(tmp_path):
    from alphacore.services._service_snapshot import file_digest
    from alphacore.storage import atomic_json

    source = tmp_path / "snapshot"
    profile = LangfuseProfile(source, cli=NoCommands())
    images = lock()
    images["release"] = "4.76.0"
    profile.initialize(images)
    for role in ("postgres", "redis", "clickhouse", "minio"):
        with tarfile.open(source / (role + ".tar"), "w") as archive:
            entry = tarfile.TarInfo("receipt.txt")
            entry.size = 7
            archive.addfile(entry, io.BytesIO(b"receipt"))
    names = [
        "profile.json",
        "secrets.json",
        *(role + ".tar" for role in ("postgres", "redis", "clickhouse", "minio")),
    ]
    atomic_json(
        source / "manifest.json",
        {
            "schema": "alphacore.service-snapshot.v1",
            "profile_id": profile.config()["id"],
            "engine_cut": "all_service_writers_stopped",
            "native_cut": "not_included",
            "files": {name: file_digest(source / name) for name in names},
        },
    )
    return source


def test_staged_upgrade_preserves_original_and_never_starts_services(tmp_path, stopped_snapshot):
    class ImportVolumes(NoCommands):
        def __init__(self):
            self.imported = []

        def rootless(self):
            return True

        def inspect_volume(self, name, *, check):
            return PodmanResult(("podman", "volume", "inspect", name), 1, "", "absent")

        def create_volume(self, name, *, labels):
            assert labels.keys() == {"dev.alphacore.langfuse-profile"}
            return name

        def import_volume(self, name, source):
            with pytest.raises(LeaseBusyError):
                profile.start()
            with pytest.raises(LeaseBusyError):
                profile.backup(tmp_path / "concurrent-backup")
            progress = json.loads((profile.directory / "restore.json").read_text())
            assert progress["state"] == "importing"
            self.imported.append((name, source))

    cli = ImportVolumes()
    before = {
        name: (stopped_snapshot / name).read_bytes()
        for name in ("profile.json", "secrets.json", "manifest.json")
    }
    profile = LangfuseProfile(tmp_path / "upgraded", cli=cli)
    result = profile.restore(stopped_snapshot, target_image_lock=lock())
    assert result["state"] == "restored" and result["started"] is False
    assert profile.config()["image_lock"]["release"] == "4.77.0"
    assert (profile.directory / "secrets.json").read_bytes() == before["secrets.json"]
    assert len(cli.imported) == 4
    assert all((stopped_snapshot / name).read_bytes() == value for name, value in before.items())
    assert profile.config()["id"] != json.loads(before["profile.json"])["id"]


def test_rootful_restore_cannot_create_destination(tmp_path, stopped_snapshot):
    class Rootful(NoCommands):
        def rootless(self):
            return False

    target = tmp_path / "restore"
    with pytest.raises(ValueError, match="rootless"):
        LangfuseProfile(target, cli=Rootful()).restore(stopped_snapshot)
    assert not target.exists()


def test_unsupported_upgrade_cannot_create_destination(tmp_path, stopped_snapshot):
    images = lock()
    images["release"] = "4.76.0"
    target = tmp_path / "restore"
    with pytest.raises(ValueError, match="staged upgrade"):
        LangfuseProfile(target, cli=NoCommands()).restore(
            stopped_snapshot, target_image_lock=images
        )
    assert not target.exists()


def test_interrupted_restore_remains_blocked_after_reopen(tmp_path, stopped_snapshot):
    class InterruptedImport(NoCommands):
        def rootless(self):
            return True

        def inspect_volume(self, name, *, check):
            return PodmanResult(("podman", "volume", "inspect", name), 1, "", "absent")

        def create_volume(self, name, *, labels):
            return name

        def import_volume(self, name, source):
            raise OSError("constructed interrupted import")

    target = tmp_path / "restore"
    with pytest.raises(OSError, match="interrupted"):
        LangfuseProfile(target, cli=InterruptedImport()).restore(stopped_snapshot)
    reopened = LangfuseProfile(target, cli=NoCommands())
    with pytest.raises(ValueError, match="incomplete"):
        reopened.start()
