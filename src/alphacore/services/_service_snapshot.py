"""Private stopped-service snapshots; restore validates bytes before side effects."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import stat
import tarfile
from pathlib import Path, PurePosixPath

from alphacore.services._langfuse_config import VOLUMES, new_config, validate_lock
from alphacore.storage import FileLease, atomic_bytes, atomic_json, read_bytes

LIMIT = 4 * 1024**3


def file_digest(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Snapshot entries must be regular files")
        if info.st_size > LIMIT:
            raise ValueError("Snapshot exceeds its 4 GiB admission")
        digest, size = hashlib.sha256(), 0
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            if size > LIMIT:
                raise ValueError("Snapshot exceeds its 4 GiB admission")
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "bytes": size}


def validate_archive(path):
    """Never extract in the host. Restrict archive paths, links and file kinds."""
    count, expanded = 0, 0
    with tarfile.open(path, mode="r|") as archive:
        for member in archive:
            count += 1
            expanded += member.size
            if member.size < 0 or expanded > LIMIT:
                raise ValueError("Expanded volume snapshot exceeds its 4 GiB admission")
            if count > 100000:
                raise ValueError("Volume snapshot exceeds its 100000-entry admission")
            name = PurePosixPath(member.name)
            if (
                name.is_absolute()
                or ".." in name.parts
                or not (member.isfile() or member.isdir() or member.issym() or member.islnk())
            ):
                raise ValueError("Unsafe volume snapshot entry")
            if member.issym() or member.islnk():
                target = member.linkname
                if member.issym():
                    target = posixpath.join(posixpath.dirname(member.name), target)
                target = posixpath.normpath(target)
                if target.startswith("/") or target == ".." or target.startswith("../"):
                    raise ValueError("Volume snapshot link escapes its volume")


def backup(profile, destination, *, native_bundle=None, native_quiesced=False):
    if native_bundle is not None and (
        not isinstance(native_bundle, bytes)
        or len(native_bundle) > 64 * 1024 * 1024
        or native_quiesced is not True
    ):
        raise ValueError(
            "Native bundle requires bounded private bytes and declared writer quiescence"
        )
    config = profile.config()
    target = Path(destination).expanduser().absolute()
    if any(path.is_symlink() for path in (target, *target.parents)):
        raise ValueError("Snapshot directory must not use symbolic links")
    with FileLease.acquire(profile.directory / "operation.lock"):
        from alphacore.services._langfuse_ai import service_images

        for role in service_images(config):
            container = profile._container(config, role)
            if container is not None and container.get("State", {}).get("Running"):
                raise ValueError("Stop all engine writers before taking a snapshot")
        for role in VOLUMES:
            result = profile.cli.inspect_volume(profile._name(config, role + "-data"))
            profile._owned(json.loads(result.stdout)[0], config)
        target.mkdir(parents=True, mode=0o700, exist_ok=False)
        inventory = {}
        for name in ("profile.json", "secrets.json"):
            atomic_bytes(target / name, read_bytes(profile.directory, name, limit=64 * 1024))
            inventory[name] = file_digest(target / name)
        if native_bundle is not None:
            atomic_bytes(target / "native.bundle.json", native_bundle)
            inventory["native.bundle.json"] = file_digest(target / "native.bundle.json")
        for role in VOLUMES:
            name = role + ".tar"
            atomic_bytes(target / name, b"")
            profile.cli.export_volume(profile._name(config, role + "-data"), str(target / name))
            (target / name).chmod(0o600)
            inventory[name] = file_digest(target / name)
            if sum(item["bytes"] for item in inventory.values()) > LIMIT:
                raise ValueError("Coordinated snapshot exceeds its 4 GiB admission")
            validate_archive(target / name)
        manifest = {
            "schema": "alphacore.service-snapshot.v1",
            "profile_id": config["id"],
            "engine_cut": "all_service_writers_stopped",
            "native_cut": "caller_declared_quiescence"
            if native_bundle is not None
            else "not_included",
            "files": inventory,
        }
        atomic_json(target / "manifest.json", manifest)
    return {
        "state": "completed",
        "manifest": file_digest(target / "manifest.json"),
        "native_included": native_bundle is not None,
        "path": str(target),
    }


def restore(profile, snapshot, *, target_image_lock=None, ai_profile=None):
    source = Path(snapshot).expanduser().absolute()
    if any(path.is_symlink() for path in (source, *source.parents)):
        raise ValueError("Snapshot directory must not use symbolic links")
    manifest = json.loads(read_bytes(source, "manifest.json", limit=128 * 1024))
    names = {"profile.json", "secrets.json", *(role + ".tar" for role in VOLUMES)}
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema") != "alphacore.service-snapshot.v1"
        or not isinstance(manifest.get("files"), dict)
        or set(manifest["files"]) not in (names, names | {"native.bundle.json"})
        or manifest.get("engine_cut") != "all_service_writers_stopped"
    ):
        raise ValueError("Invalid coordinated service snapshot inventory")
    total = 0
    for name, expected in manifest["files"].items():
        actual = file_digest(source / name)
        if actual != expected:
            raise ValueError("Coordinated service snapshot digest changed")
        total += actual["bytes"]
        if total > LIMIT:
            raise ValueError("Snapshot exceeds its 4 GiB admission")
        if name.endswith(".tar"):
            validate_archive(source / name)
    original = type(profile)(source, cli=profile.cli)
    config = original.config()
    original._values()
    if manifest.get("profile_id") != config["id"]:
        raise ValueError("Snapshot profile identity does not match its configuration")
    lock = config["image_lock"]
    if target_image_lock is not None:
        validate_lock(target_image_lock)
        if (lock["release"], target_image_lock["release"]) != ("4.76.0", "4.77.0"):
            raise ValueError("Only the explicit 4.76.0 to 4.77.0 staged upgrade is supported")
        lock = target_image_lock
    if profile.directory.exists():
        raise ValueError("Service restore requires a new empty destination")
    if not profile.cli.rootless():
        raise ValueError("This service profile requires rootless Podman")
    progress = {
        "state": "importing",
        "source_manifest": file_digest(source / "manifest.json"),
        "original_profile_id": config["id"],
        "source_release": config["image_lock"]["release"],
        "target_release": lock["release"],
        "imported": [],
    }
    profile._prepare(
        new_config(lock, config["ports"]["web"], config["ports"]["media"], ai=ai_profile),
        restore_progress=progress,
    )
    with FileLease.acquire(profile.directory / "operation.lock"):
        atomic_bytes(
            profile.directory / "secrets.json", read_bytes(source, "secrets.json", limit=16 * 1024)
        )
        current = profile.config()
        for role in VOLUMES:
            name = profile._name(current, role + "-data")
            result = profile.cli.inspect_volume(name, check=False)
            if result.ok:
                raise PermissionError("Restore destination volume already exists")
            profile.cli.create_volume(
                name, labels={"dev.alphacore.langfuse-profile": current["id"]}
            )
            profile.cli.import_volume(name, str(source / (role + ".tar")))
            progress["imported"].append(role)
            atomic_json(profile.directory / "restore.json", progress)
        native = None
        if "native.bundle.json" in manifest["files"]:
            native = profile.directory / "native.bundle.json"
            atomic_bytes(native, read_bytes(source, "native.bundle.json", limit=64 * 1024 * 1024))
        progress["state"] = "completed"
        atomic_json(profile.directory / "restore.json", progress)
    return {
        "state": "restored",
        "id": current["id"],
        "started": False,
        "native_bundle": str(native) if native else None,
        "native_restore_owner": "Diana",
        "ai_requires_explicit_readmission": config.get("ai") is not None and ai_profile is None,
    }
