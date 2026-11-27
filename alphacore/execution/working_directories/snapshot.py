# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Deterministic workspace snapshot and restore support."""

from __future__ import annotations

import copy
import hashlib
import io
import logging
import os
import pathlib
import re
import shutil
import subprocess
import tarfile
import tempfile

from alphacore.storage.files import publish_content, read_bytes

logger = logging.getLogger(__name__)


class SnapshotError(Exception):
    """Raised when a workspace snapshot/restore operation fails (fail-loud)."""


class WorkspaceSnapshotter:
    """Snapshot/restore a workspace directory by tar/copy (local) or git (Docker).

    Canonical tar bytes live either in memory or in the caller's on-disk store.
    Restore validates and extracts in private staging before replacing contents.
    The caller must hold exclusive workspace access throughout restore.
    """

    def __init__(self, store_root: str | pathlib.Path | None = None) -> None:
        """Args:
        store_root: optional directory to persist snapshot tarballs. When
            omitted, snapshots are held in memory (keyed by their content ref) —
            adequate for in-process round-trips and unit tests.
        """
        self._store_root: pathlib.Path | None = (
            pathlib.Path(store_root).resolve() if store_root is not None else None
        )
        self._mem_store: dict[str, bytes] | None = {} if self._store_root is None else None
        if self._store_root is not None:
            self._store_root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # tar/copy path (local-subprocess workspaces)
    # ------------------------------------------------------------------
    def snapshot(self, workspace: str | pathlib.Path) -> str:
        """Snapshot ``workspace`` (a host directory) → a deterministic ref string.

        The ref is ``sha256`` over canonical, timestamp-free tar bytes, so an
        identical tree always produces an identical ref.
        """
        root = pathlib.Path(workspace)
        if not root.is_dir():
            raise SnapshotError(f"workspace {root} is not a directory")
        self._check_store_separation(root)

        tar_bytes = self._make_canonical_tar(root)
        ref = hashlib.sha256(tar_bytes).hexdigest()
        self._persist(ref, tar_bytes)
        logger.debug("Snapshotted %s -> %s", root, ref)
        return ref

    def restore(self, workspace: str | pathlib.Path, ref: str) -> None:
        """Restore ``workspace`` to the state captured by ``ref``.

        Invalid input leaves the current workspace intact. Contents are moved
        only after staging succeeds; a failed commit rolls its moves back.
        """
        root = pathlib.Path(workspace).absolute()
        lexical = pathlib.Path(os.path.normpath(root))
        # Reject root aliases before following symlinked prefixes. On macOS,
        # /tmp/.. otherwise resolves through /private/tmp to /private.
        if lexical == pathlib.Path(lexical.anchor) or root.is_symlink():
            raise SnapshotError("workspace must be a real directory below the filesystem root")
        root = root.resolve()
        if root == pathlib.Path(root.anchor):
            raise SnapshotError("workspace must be a real directory below the filesystem root")
        if root.exists() and not root.is_dir():
            raise SnapshotError(f"workspace {root} is not a directory")
        self._check_store_separation(root)
        tar_bytes = self._load(ref)
        try:
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".snapshot-restore-", dir=root) as holder:
                staging = pathlib.Path(holder) / "workspace"
                staging.mkdir()
                with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tar:
                    self._extract_data_tar(tar, staging)
                self._commit_restore(staging, root)
        except (OSError, tarfile.TarError, ValueError) as exc:
            raise SnapshotError(f"workspace restore failed: {exc}") from exc
        logger.debug("Restored %s from %s", root, ref)

    def _check_store_separation(self, root: pathlib.Path) -> None:
        if self._store_root is not None:
            workspace, store = root.resolve(), self._store_root.resolve()
            if workspace.is_relative_to(store) or store.is_relative_to(workspace):
                raise SnapshotError("workspace and snapshot store must not overlap")

    @staticmethod
    def _commit_restore(staging: pathlib.Path, root: pathlib.Path) -> None:
        # Keep the root inode: mounted workspaces and leases can retain it.
        # Both roots belong to the writable workspace filesystem, including
        # when the workspace is a mount whose parent is read-only/different.
        backup = pathlib.Path(tempfile.mkdtemp(prefix=".snapshot-previous-", dir=root))
        moved, installed = [], []
        try:
            for child in list(root.iterdir()):
                if child in (backup, staging.parent):
                    continue
                os.replace(child, backup / child.name)
                moved.append(child.name)
            for child in list(staging.iterdir()):
                if child.name in (backup.name, staging.parent.name):
                    raise SnapshotError("snapshot member conflicts with active restore staging")
                os.replace(child, root / child.name)
                installed.append(child.name)
        except BaseException:
            try:
                for name in reversed(installed):
                    os.replace(root / name, staging / name)
                for name in reversed(moved):
                    os.replace(backup / name, root / name)
            except BaseException as rollback_error:
                # This directory owns the only recoverable old bytes. Never
                # auto-delete it if the filesystem also refused rollback.
                raise SnapshotError(
                    f"restore rollback failed; originals retained at {backup}"
                ) from rollback_error
            WorkspaceSnapshotter._discard_restore_backup(backup)
            raise
        WorkspaceSnapshotter._discard_restore_backup(backup)

    @staticmethod
    def _discard_restore_backup(backup: pathlib.Path) -> None:
        try:
            shutil.rmtree(backup)
        except OSError:
            logger.warning("could not remove workspace restore backup %s", backup, exc_info=True)

    # ------------------------------------------------------------------
    # git path (Docker workspaces) — reuses the CLISandboxEnv reset idiom
    # ------------------------------------------------------------------
    def snapshot_git(self, workspace: str | pathlib.Path) -> str:
        """Snapshot a git workspace → the current ``HEAD`` commit SHA (the ref).

        Mirrors the ``CLISandboxEnv`` git idiom; the returned SHA is what restore
        resets to. Uncommitted changes are NOT captured by the ref itself — the
        ref is the committed baseline, exactly like ``git reset --hard HEAD``.
        """
        root = pathlib.Path(workspace)
        try:
            out = subprocess.run(  # noqa: S603,S607 — fixed git argv, trusted host repo
                ["git", "rev-parse", "HEAD"],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
            )
        except (subprocess.CalledProcessError, OSError) as exc:
            raise SnapshotError(f"git snapshot failed for {root}: {exc}") from exc
        return out.stdout.strip()

    def restore_git(self, workspace: str | pathlib.Path, ref: str) -> None:
        """Restore a git workspace to ``ref`` via ``git reset --hard && git clean -fd``."""
        root = pathlib.Path(workspace)
        try:
            subprocess.run(  # noqa: S603,S607 — fixed git argv, trusted host repo
                ["git", "reset", "--hard", ref],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
            )
            subprocess.run(  # noqa: S603,S607
                ["git", "clean", "-fd"],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
            )
        except (subprocess.CalledProcessError, OSError) as exc:
            raise SnapshotError(f"git restore failed for {root}: {exc}") from exc

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_data_tar(tar: tarfile.TarFile, root: pathlib.Path) -> None:
        """Apply PEP 706 data-filter semantics, including on Python 3.10."""

        try:
            if hasattr(tarfile, "data_filter"):
                tar.extractall(root, filter="data")  # noqa: S202
                return

            destination = os.path.realpath(root)
            for original in tar:
                member = copy.copy(original)
                WorkspaceSnapshotter._validate_legacy_tar_member(member, destination)
                # Python 3.10 has no extraction filter argument. Every member and
                # link target has been checked against the real destination above.
                tar.extract(member, root, set_attrs=True, numeric_owner=False)  # noqa: S202
        except SnapshotError:
            raise
        except (OSError, tarfile.TarError, ValueError) as exc:
            raise SnapshotError(f"unsafe or invalid workspace snapshot: {exc}") from exc

    @staticmethod
    def _validate_legacy_tar_member(member: tarfile.TarInfo, destination: str) -> None:
        """Validate and restrict one member before Python 3.10 extracts it."""

        if not member.name or os.path.isabs(member.name):
            raise SnapshotError(f"unsafe absolute snapshot member {member.name!r}")
        target = os.path.realpath(os.path.join(destination, member.name))
        if os.path.commonpath((target, destination)) != destination:
            raise SnapshotError(f"snapshot member {member.name!r} escapes the workspace")

        if not (member.isreg() or member.isdir() or member.issym() or member.islnk()):
            raise SnapshotError(f"snapshot member {member.name!r} is a special file")

        member.mode &= 0o755
        if member.isreg() or member.islnk():
            if not member.mode & 0o100:
                member.mode &= ~0o111
            member.mode |= 0o600
        member.uid = 0
        member.gid = 0
        member.uname = ""
        member.gname = ""

        if not (member.issym() or member.islnk()):
            return
        if os.path.isabs(member.linkname):
            raise SnapshotError(f"snapshot link {member.name!r} has an absolute target")
        member.linkname = os.path.normpath(member.linkname)
        link_base = os.path.dirname(target) if member.issym() else destination
        link_target = os.path.realpath(os.path.join(link_base, member.linkname))
        if os.path.commonpath((link_target, destination)) != destination:
            raise SnapshotError(f"snapshot link {member.name!r} escapes the workspace")

    @staticmethod
    def _make_canonical_tar(root: pathlib.Path) -> bytes:
        """Build a deterministic, timestamp-free tar of ``root``'s contents.

        Members are added in sorted relative-path order with mtime/uid/gid zeroed
        so the byte output (and therefore its sha256 ref) is reproducible.
        """
        buffer = io.BytesIO()
        files = sorted(
            (p for p in root.rglob("*")),
            key=lambda p: p.relative_to(root).as_posix(),
        )
        with tarfile.open(fileobj=buffer, mode="w:") as tar:
            for path in files:
                arcname = path.relative_to(root).as_posix()
                info = tar.gettarinfo(str(path), arcname=arcname)
                # Zero out non-content metadata for determinism.
                info.mtime = 0
                info.uid = 0
                info.gid = 0
                info.uname = ""
                info.gname = ""
                if info.isreg():
                    with path.open("rb") as handle:
                        tar.addfile(info, handle)
                else:
                    tar.addfile(info)
        return buffer.getvalue()

    def _load(self, ref: str) -> bytes:
        """Read one bounded reference using the historical flat-tar layout."""
        if not isinstance(ref, str) or re.fullmatch(r"[0-9a-f]{64}", ref) is None:
            raise SnapshotError("snapshot ref must be a lowercase SHA-256 content address")
        try:
            if self._mem_store is not None:
                if ref not in self._mem_store:
                    raise SnapshotError(f"unknown snapshot ref {ref}")
                return self._mem_store[ref]
            path = self._store_root / f"{ref}.tar"
            content = read_bytes(self._store_root, path.name, limit=max(1, path.stat().st_size))
            if hashlib.sha256(content).hexdigest() != ref:
                raise SnapshotError("snapshot contents differ from their reference")
            return content
        except (OSError, ValueError) as exc:
            raise SnapshotError(f"snapshot {ref} is unavailable: {exc}") from exc

    def _persist(self, ref: str, content: bytes) -> None:
        if self._mem_store is not None:
            self._mem_store[ref] = content
            return
        temporary = tempfile.NamedTemporaryFile(dir=self._store_root, delete=False)
        path = pathlib.Path(temporary.name)
        try:
            with temporary:
                temporary.write(content)
                temporary.flush()
                os.fsync(temporary.fileno())
            publish_content(path, self._store_root / f"{ref}.tar", digest=ref)
        except (OSError, ValueError) as exc:
            raise SnapshotError(f"snapshot publication failed: {exc}") from exc
        finally:
            path.unlink(missing_ok=True)
