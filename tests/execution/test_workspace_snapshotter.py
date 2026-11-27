"""Unit tests for the WorkspaceSnapshotter (02-02, EXEC-04).

The tar/copy path runs in the GPU/Docker-free quick suite: snapshot a directory,
mutate + delete files, restore, and assert the filesystem byte-matches the
snapshot. The git path is exercised against a throwaway local repo (git is
present in this env) and marked ``docker`` only where it needs the sandbox; here
it runs against a plain temp git repo so it stays in the quick suite.

No Docker/Ray imports at module top level (acceptance criterion).
"""

from __future__ import annotations

import gc
import hashlib
import io
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tracemalloc

import pytest

from alphacore.execution.workspace import SnapshotError, WorkspaceSnapshotter


def _read_tree(root: pathlib.Path) -> dict[str, bytes]:
    """Return {relative-posix-path: bytes} for every regular file under root."""
    out: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[path.relative_to(root).as_posix()] = path.read_bytes()
    return out


def _legacy_archive(store, content):
    store.mkdir(exist_ok=True)
    ref = hashlib.sha256(content).hexdigest()
    (store / f"{ref}.tar").write_bytes(content)
    return ref


def test_malformed_archive_preserves_current_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "unsaved.txt").write_bytes(b"keep current work")
    store = tmp_path / "snapshots"
    ref = _legacy_archive(store, b"not a tar archive")
    with pytest.raises((SnapshotError, tarfile.TarError)):
        WorkspaceSnapshotter(store).restore(workspace, ref)
    assert _read_tree(workspace) == {"unsaved.txt": b"keep current work"}


@pytest.mark.parametrize("workspace", ["/tmp/..", "/tmp/../"])
def test_root_alias_is_rejected_before_loading_or_touching_contents(workspace, monkeypatch):
    snapshotter = WorkspaceSnapshotter()
    monkeypatch.setattr(
        snapshotter, "_load", lambda ref: pytest.fail("root alias reached archive loading")
    )
    with pytest.raises(SnapshotError, match="filesystem root"):
        snapshotter.restore(workspace, "a" * 64)


def test_snapshot_store_binds_its_actual_directory_once(tmp_path):
    workspace, store, other = (tmp_path / name for name in ("workspace", "store", "other"))
    for path in (workspace, store, other):
        path.mkdir()
    (workspace / "value").write_bytes(b"admitted contents")
    alias = tmp_path / "store-link"
    alias.symlink_to(store, target_is_directory=True)
    snapshotter = WorkspaceSnapshotter(alias)
    ref = snapshotter.snapshot(workspace)
    alias.unlink()
    alias.symlink_to(other, target_is_directory=True)
    (workspace / "value").write_bytes(b"current work")
    snapshotter.restore(workspace, ref)
    assert (workspace / "value").read_bytes() == b"admitted contents"
    assert not list(other.iterdir())


def test_legacy_archive_must_match_its_reference_before_restore(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "value").write_bytes(b"original")
    store = tmp_path / "snapshots"
    ref = _legacy_archive(store, WorkspaceSnapshotter._make_canonical_tar(workspace))
    (workspace / "value").write_bytes(b"substituted")
    (store / f"{ref}.tar").write_bytes(WorkspaceSnapshotter._make_canonical_tar(workspace))
    with pytest.raises(SnapshotError):
        WorkspaceSnapshotter(store).restore(workspace, ref)
    assert (workspace / "value").read_bytes() == b"substituted"


def test_snapshot_reference_cannot_select_a_foreign_archive(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "value").write_bytes(b"original")
    (tmp_path / "foreign.tar").write_bytes(WorkspaceSnapshotter._make_canonical_tar(workspace))
    (workspace / "value").write_bytes(b"current")
    with pytest.raises(SnapshotError):
        WorkspaceSnapshotter(tmp_path / "store").restore(workspace, "../foreign")
    assert (workspace / "value").read_bytes() == b"current"


def test_disk_snapshots_do_not_retain_all_archive_bytes(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "payload").write_bytes(b"x" * (256 * 1024))
    snapshotter = WorkspaceSnapshotter(tmp_path / "store")
    snapshotter.snapshot(workspace)
    gc.collect()
    tracemalloc.start()
    try:
        for number in range(8):
            (workspace / "counter").write_text(str(number))
            snapshotter.snapshot(workspace)
        gc.collect()
        retained, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert retained < 256 * 1024, f"disk snapshots retained {retained} bytes in memory"


def test_restore_keeps_workspace_inode(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "value").write_bytes(b"original")
    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot(workspace)
    inode = workspace.stat().st_ino
    snapshotter.restore(workspace, ref)
    assert workspace.stat().st_ino == inode


def test_restore_needs_no_write_access_to_workspace_parent(tmp_path):
    if os.getuid() == 0:
        pytest.skip("permission regression requires an ordinary user")
    parent = tmp_path / "mounted-parent"
    workspace = parent / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "value").write_bytes(b"snapshot")
    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot(workspace)
    (workspace / "value").write_bytes(b"current")
    parent.chmod(0o555)
    try:
        snapshotter.restore(workspace, ref)
        assert _read_tree(workspace) == {"value": b"snapshot"}
    finally:
        parent.chmod(0o755)


def test_restore_rolls_back_a_failed_commit(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "restored").write_bytes(b"snapshot")
    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot(workspace)
    (workspace / "restored").unlink()
    (workspace / "unsaved").write_bytes(b"keep")
    original_replace = os.replace

    def refuse_install(source, target, *args, **kwargs):
        if pathlib.Path(target) == workspace / "restored":
            raise OSError("injected restore commit failure")
        return original_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", refuse_install)
    with pytest.raises(SnapshotError, match="injected restore commit failure"):
        snapshotter.restore(workspace, ref)
    assert _read_tree(workspace) == {"unsaved": b"keep"}


def test_failed_rollback_retains_originals_for_recovery(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "restored").write_bytes(b"snapshot")
    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot(workspace)
    (workspace / "restored").unlink()
    (workspace / "unsaved").write_bytes(b"keep")
    original_replace = os.replace

    def refuse_workspace_write(source, target, *args, **kwargs):
        if pathlib.Path(target).parent == workspace:
            raise OSError("workspace became unavailable")
        return original_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", refuse_workspace_write)
    with pytest.raises(SnapshotError, match="originals retained"):
        snapshotter.restore(workspace, ref)
    backups = list(workspace.glob(".snapshot-previous-*"))
    assert len(backups) == 1
    assert _read_tree(backups[0]) == {"unsaved": b"keep"}


@pytest.mark.parametrize("rollback", [False, True])
def test_backup_cleanup_does_not_change_restore_outcome(tmp_path, monkeypatch, caplog, rollback):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    value = workspace / "value"
    value.write_text("snapshot")
    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot(workspace)
    value.write_text("current")
    original_replace = os.replace
    original_rmtree = shutil.rmtree

    def replace(source, target, *args, **kwargs):
        if rollback and pathlib.Path(source).parent.name == "workspace" and target == value:
            raise OSError("injected install failure")
        return original_replace(source, target, *args, **kwargs)

    def fail_cleanup(path, *args, **kwargs):
        if pathlib.Path(path).name.startswith(".snapshot-previous-"):
            raise PermissionError("injected backup cleanup failure")
        return original_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(shutil, "rmtree", fail_cleanup)
    if rollback:
        with pytest.raises(SnapshotError, match="injected install failure"):
            snapshotter.restore(workspace, ref)
    else:
        snapshotter.restore(workspace, ref)
    assert value.read_text() == ("current" if rollback else "snapshot")
    assert "could not remove workspace restore backup" in caplog.text


def test_unsafe_late_member_does_not_change_live_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "unsaved").write_bytes(b"keep")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:") as archive:
        for name in ("valid", "../escape"):
            member = tarfile.TarInfo(name)
            member.size = 1
            archive.addfile(member, io.BytesIO(b"x"))
    store = tmp_path / "store"
    ref = _legacy_archive(store, buffer.getvalue())
    with pytest.raises(SnapshotError):
        WorkspaceSnapshotter(store).restore(workspace, ref)
    assert _read_tree(workspace) == {"unsaved": b"keep"}
    assert not (tmp_path / "escape").exists()


@pytest.mark.parametrize("operation", ["snapshot", "restore"])
def test_workspace_must_not_contain_its_snapshot_store(tmp_path, operation):
    snapshotter = WorkspaceSnapshotter(tmp_path / "store")
    with pytest.raises(SnapshotError, match="overlap"):
        if operation == "snapshot":
            snapshotter.snapshot(tmp_path)
        else:
            snapshotter.restore(tmp_path, "0" * 64)


def test_workspace_snapshot_import_requires_only_standard_library(tmp_path):
    code = """
import importlib.abc
import sys
from pathlib import Path
class NoPydantic(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] == 'pydantic':
            raise AssertionError('Workspace snapshots require no Pydantic')
sys.meta_path.insert(0, NoPydantic())
import alphacore
from alphacore.execution.workspace import WorkspaceSnapshotter
assert Path(alphacore.__file__).resolve().parent == Path(sys.argv[1])
assert WorkspaceSnapshotter is not None
"""
    # Target this checkout from a working directory outside the package.
    root = pathlib.Path(__file__).resolve().parents[2]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(root)
    subprocess.run(
        [sys.executable, "-c", code, str(root / "alphacore")],
        cwd=tmp_path,
        env=environment,
        check=True,
    )


# ---------------------------------------------------------------------------
# tar/copy path round-trip (the quick-suite acceptance test)
# ---------------------------------------------------------------------------
def test_snapshot_restore_round_trip(tmp_path: pathlib.Path) -> None:
    """snapshot -> add a file + delete an existing file -> restore -> byte-match."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "keep.txt").write_text("keep-me")
    (ws / "delete_me.txt").write_text("original-content")
    sub = ws / "nested"
    sub.mkdir()
    (sub / "deep.txt").write_text("deep-original")

    snapshotter = WorkspaceSnapshotter()
    before = _read_tree(ws)
    ref = snapshotter.snapshot(ws)
    assert isinstance(ref, str) and ref

    # Mutate the workspace: add a new file, delete one, modify another.
    (ws / "newfile.txt").write_text("should-disappear-on-restore")
    (ws / "delete_me.txt").unlink()
    (sub / "deep.txt").write_text("MUTATED")

    assert _read_tree(ws) != before  # sanity: we actually changed it

    snapshotter.restore(ws, ref)
    after = _read_tree(ws)
    assert after == before


def test_snapshot_ref_is_deterministic(tmp_path: pathlib.Path) -> None:
    """Identical content with DIFFERENT mtimes yields an identical ref (XCUT-04).

    Regression for #29-A1: the previous version built two same-second trees, so
    it stayed green even when ``info.mtime = 0`` was removed (mtimes already
    matched). This version snapshots, then rewinds every file's mtime far into
    the past and snapshots again — the refs match ONLY because the snapshotter
    zeroes mtime. Drop ``info.mtime = 0`` and this fails.
    """
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "x.txt").write_text("same-bytes")
    (ws / "y.txt").write_text("more")

    snapshotter = WorkspaceSnapshotter()
    ref_now = snapshotter.snapshot(ws)

    # Force a wildly different mtime on every file (2001-09-09 vs ~now).
    for p in ws.rglob("*"):
        os.utime(p, (1_000_000_000, 1_000_000_000))
    ref_past = snapshotter.snapshot(ws)

    assert ref_now == ref_past, "ref must be mtime-independent (XCUT-04)"


def test_ref_is_a_nonempty_str_snapshot_token(tmp_path: pathlib.Path) -> None:
    """The ref is a non-empty str, usable as a str | None workspace-snapshot field.

    (The former Checkpoint schema type is now Reasoning-owned runtime state and no
    longer imported here; the snapshotter's contract is just a deterministic str ref.)
    """
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "f.txt").write_text("data")
    ref = WorkspaceSnapshotter().snapshot(ws)

    assert isinstance(ref, str) and ref


def test_restore_unknown_ref_fails_loud(tmp_path: pathlib.Path) -> None:
    """Restoring an unknown ref raises SnapshotError (fail-loud)."""
    ws = tmp_path / "ws"
    ws.mkdir()
    with pytest.raises(SnapshotError):
        WorkspaceSnapshotter().restore(ws, "deadbeef")


def test_snapshot_nonexistent_workspace_fails_loud(tmp_path: pathlib.Path) -> None:
    """Snapshotting a non-directory raises SnapshotError."""
    with pytest.raises(SnapshotError):
        WorkspaceSnapshotter().snapshot(tmp_path / "does-not-exist")


def test_persisted_store_round_trip(tmp_path: pathlib.Path) -> None:
    """A snapshotter with a store_root restores via a fresh instance (on-disk)."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("persisted")
    store = tmp_path / "snap_store"

    ref = WorkspaceSnapshotter(store_root=store).snapshot(ws)
    before = _read_tree(ws)
    (ws / "a.txt").write_text("changed")

    # A brand-new snapshotter (empty memory) must restore from the on-disk store.
    WorkspaceSnapshotter(store_root=store).restore(ws, ref)
    assert _read_tree(ws) == before


def test_python310_fallback_restores_snapshot(monkeypatch, tmp_path: pathlib.Path) -> None:
    """The validated fallback preserves restore support without PEP 706 APIs."""

    monkeypatch.delattr(tarfile, "data_filter", raising=False)
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "file.txt").write_text("original")
    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot(ws)
    (ws / "file.txt").write_text("mutated")

    snapshotter.restore(ws, ref)

    assert (ws / "file.txt").read_text() == "original"


def test_python310_fallback_rejects_path_traversal(
    monkeypatch,
    tmp_path: pathlib.Path,
) -> None:
    """The compatibility path must not weaken PEP 706 traversal protection."""

    monkeypatch.delattr(tarfile, "data_filter", raising=False)
    buffer = io.BytesIO()
    payload = b"escaped"
    with tarfile.open(fileobj=buffer, mode="w:") as tar:
        member = tarfile.TarInfo("../escaped.txt")
        member.size = len(payload)
        tar.addfile(member, io.BytesIO(payload))

    ws = tmp_path / "ws"
    ws.mkdir()
    store = tmp_path / "snapshots"
    ref = _legacy_archive(store, buffer.getvalue())
    snapshotter = WorkspaceSnapshotter(store)

    with pytest.raises(SnapshotError, match="escapes the workspace"):
        snapshotter.restore(ws, ref)

    assert not (tmp_path / "escaped.txt").exists()


def _link_tar(name: str, link_type: bytes, linkname: str) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:") as tar:
        member = tarfile.TarInfo(name)
        member.type = link_type
        member.linkname = linkname
        tar.addfile(member)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("link_type", "linkname", "problem"),
    [
        pytest.param(tarfile.SYMTYPE, "/etc/passwd", "absolute target", id="symlink-absolute"),
        pytest.param(tarfile.SYMTYPE, "../../outside", "escapes the workspace", id="symlink-up"),
        pytest.param(tarfile.LNKTYPE, "../outside.txt", "escapes the workspace", id="hardlink-out"),
    ],
)
def test_python310_fallback_rejects_escaping_links(
    monkeypatch,
    tmp_path: pathlib.Path,
    link_type: bytes,
    linkname: str,
    problem: str,
) -> None:
    """PEP 706's raison d'être is the link members, not just plain-file traversal."""

    monkeypatch.delattr(tarfile, "data_filter", raising=False)
    ws = tmp_path / "ws"
    ws.mkdir()
    store = tmp_path / "snapshots"
    ref = _legacy_archive(store, _link_tar("nested/link", link_type, linkname))
    snapshotter = WorkspaceSnapshotter(store)

    with pytest.raises(SnapshotError, match=problem):
        snapshotter.restore(ws, ref)

    assert not (ws / "nested" / "link").exists()
    assert not (tmp_path / "outside.txt").exists()


def test_python310_fallback_restores_safe_symlinks(
    monkeypatch,
    tmp_path: pathlib.Path,
) -> None:
    """An in-tree relative symlink survives the fallback round trip."""

    monkeypatch.delattr(tarfile, "data_filter", raising=False)
    ws = tmp_path / "ws"
    (ws / "sub").mkdir(parents=True)
    (ws / "sub" / "real.txt").write_text("linked content")
    (ws / "alias.txt").symlink_to(os.path.join("sub", "real.txt"))
    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot(ws)
    (ws / "alias.txt").unlink()
    (ws / "sub" / "real.txt").write_text("mutated")

    snapshotter.restore(ws, ref)

    assert (ws / "alias.txt").is_symlink()
    assert (ws / "alias.txt").read_text() == "linked content"


# ---------------------------------------------------------------------------
# git path round-trip (runs against a throwaway local repo — git is present)
# ---------------------------------------------------------------------------
def _git(repo: pathlib.Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def test_git_snapshot_restore_round_trip(tmp_path: pathlib.Path) -> None:
    """git path: snapshot HEAD, mutate tracked + add untracked, restore -> clean."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "tracked.txt").write_text("committed")
    _git(repo, "add", "tracked.txt")
    _git(repo, "commit", "-q", "-m", "init")

    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot_git(repo)
    assert isinstance(ref, str) and len(ref) >= 7

    # Mutate a tracked file and add an untracked one.
    (repo / "tracked.txt").write_text("DIRTY")
    (repo / "untracked.txt").write_text("remove-me")

    snapshotter.restore_git(repo, ref)

    assert (repo / "tracked.txt").read_text() == "committed"
    assert not (repo / "untracked.txt").exists()


# ---------------------------------------------------------------------------
# #29-C: untested fail-loud / defensive branches
# ---------------------------------------------------------------------------
def test_git_snapshot_on_non_git_dir_fails_loud(tmp_path: pathlib.Path) -> None:
    """snapshot_git on a plain (non-git) directory raises SnapshotError (#29-C)."""
    plain = tmp_path / "not_a_repo"
    plain.mkdir()
    with pytest.raises(SnapshotError):
        WorkspaceSnapshotter().snapshot_git(plain)


def test_git_restore_on_non_git_dir_fails_loud(tmp_path: pathlib.Path) -> None:
    """restore_git on a plain (non-git) directory raises SnapshotError (#29-C)."""
    plain = tmp_path / "not_a_repo2"
    plain.mkdir()
    with pytest.raises(SnapshotError):
        WorkspaceSnapshotter().restore_git(plain, "deadbeef")


def test_restore_wipes_symlink_in_subdir(tmp_path: pathlib.Path) -> None:
    """restore handles a symlink nested in a subdir on the wipe path (#29-C, L183).

    The snapshot predates the symlink, so restore must remove it. The symlink
    lives inside a subdir, so the removal goes through ``_rmtree`` — exercising
    its ``is_symlink()`` branch (unlink, never follow/recurse).
    """
    ws = tmp_path / "ws"
    (ws / "d").mkdir(parents=True)
    (ws / "d" / "f.txt").write_text("keep")
    snapshotter = WorkspaceSnapshotter()
    ref = snapshotter.snapshot(ws)

    target = tmp_path / "outside"
    target.mkdir()
    (ws / "d" / "link").symlink_to(target, target_is_directory=True)

    snapshotter.restore(ws, ref)
    assert not (ws / "d" / "link").exists()  # symlink removed, not followed
    assert (ws / "d" / "f.txt").read_text() == "keep"
    assert target.exists()  # the symlink's target was NOT recursed into / deleted


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-x", "-q"]))
