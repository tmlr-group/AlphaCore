"""Owned-file integrity across symlinks, bounded reads and interrupted writes."""

import json
import os
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest

from alphacore import storage


@pytest.mark.parametrize("name", ["", ".", "..", "../escape", "/absolute"])
def test_reader_rejects_non_relative_files(tmp_path, name):
    with pytest.raises(ValueError, match="relative file"):
        storage.read_bytes(tmp_path, name, limit=16)


@pytest.mark.parametrize("limit", [-1, 0, True, 1.5])
def test_reader_refuses_unbounded_or_invalid_limit(tmp_path, limit):
    with pytest.raises(ValueError, match="positive integer"):
        storage.read_bytes(tmp_path, "anything", limit=limit)


def test_reader_refuses_file_and_ancestor_links_and_fifo(tmp_path):
    root = tmp_path / "owned"
    root.mkdir()
    (tmp_path / "secret").write_text("protected", encoding="utf-8")
    (root / "link").symlink_to(tmp_path / "secret")
    (root / "parent").symlink_to(tmp_path, target_is_directory=True)
    for name in ("link", "parent/secret"):
        with pytest.raises(OSError):
            storage.read_bytes(root, name, limit=100)
    os.mkfifo(root / "fifo")
    with pytest.raises(ValueError, match="regular file"):
        storage.read_bytes(root, "fifo", limit=100)


def test_reader_caps_a_file_that_grows_after_fstat(tmp_path, monkeypatch):
    path = tmp_path / "growing"
    path.write_bytes(b"a")
    original = os.fstat

    def grow(fd):
        info = original(fd)
        path.write_bytes(b"x" * 100)
        return info

    monkeypatch.setattr(storage.os, "fstat", grow)
    with pytest.raises(ValueError, match="size limit"):
        storage.read_bytes(tmp_path, path.name, limit=8)


def test_reader_refuses_file_substitution_at_open(tmp_path, monkeypatch):
    path = tmp_path / "selected"
    path.write_text("public", encoding="utf-8")
    protected = tmp_path / "protected"
    protected.write_text("private", encoding="utf-8")
    original = os.open

    def substitute(name, flags, *args, **kwargs):
        if name == "selected":
            path.unlink()
            path.symlink_to(protected)
        return original(name, flags, *args, **kwargs)

    monkeypatch.setattr(storage.os, "open", substitute)
    with pytest.raises(OSError):
        storage.read_bytes(tmp_path, "selected", limit=100)


def test_atomic_json_ignores_old_predictable_temporary_link(tmp_path):
    protected = tmp_path / "unrelated"
    protected.write_text("unchanged", encoding="utf-8")
    target = tmp_path / "state.json"
    old_temporary = target.with_suffix(".tmp")
    old_temporary.symlink_to(protected)
    storage.atomic_json(target, {"content": "public", "unicode": "café"})
    assert protected.read_text(encoding="utf-8") == "unchanged"
    assert old_temporary.is_symlink()
    assert json.loads(target.read_text(encoding="utf-8")) == {
        "content": "public",
        "unicode": "café",
    }
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_atomic_json_replaces_destination_link_without_following_it(tmp_path):
    protected = tmp_path / "unrelated"
    protected.write_text("unchanged", encoding="utf-8")
    target = tmp_path / "state.json"
    target.symlink_to(protected)
    storage.atomic_json(target, {"version": 1})
    assert protected.read_text(encoding="utf-8") == "unchanged"
    assert not target.is_symlink()


def test_atomic_json_failure_retains_previous_and_cleans_own_file(tmp_path, monkeypatch):
    target = tmp_path / "state.json"
    storage.atomic_json(target, {"version": 1})

    def fail(*args, **kwargs):
        raise OSError("injected write failure")

    monkeypatch.setattr(storage.os, "replace", fail)
    with pytest.raises(OSError, match="injected"):
        storage.atomic_json(target, {"version": 2})
    assert json.loads(target.read_text(encoding="utf-8")) == {"version": 1}
    assert list(tmp_path.iterdir()) == [target]


def test_invalid_json_fails_before_replacing_state(tmp_path):
    target = tmp_path / "state.json"
    storage.atomic_json(target, {"version": 1})
    with pytest.raises(ValueError):
        storage.atomic_json(target, {"value": float("nan")})
    assert json.loads(target.read_text(encoding="utf-8")) == {"version": 1}
    assert list(tmp_path.iterdir()) == [target]


def test_concurrent_atomic_writers_leave_one_complete_record_and_no_temporary_files(tmp_path):
    target = tmp_path / "state.json"
    values = [{"writer": index, "payload": str(index) * 1_000} for index in range(16)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda value: storage.atomic_json(target, value), values))
    assert json.loads(target.read_text(encoding="utf-8")) in values
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_json_refuses_parent_substitution(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(actual, target_is_directory=True)
    with pytest.raises(OSError):
        storage.atomic_json(linked / "state.json", {"value": 1})
    assert list(actual.iterdir()) == []


def test_directory_sync_failure_is_visible_after_complete_replacement(tmp_path, monkeypatch):
    target = tmp_path / "state.json"
    original = os.fsync

    def fail_directory(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("directory durability unconfirmed")
        return original(fd)

    monkeypatch.setattr(storage.os, "fsync", fail_directory)
    with pytest.raises(OSError, match="durability unconfirmed"):
        storage.atomic_json(target, {"version": 2})
    assert json.loads(target.read_text(encoding="utf-8")) == {"version": 2}
    assert list(tmp_path.iterdir()) == [target]
