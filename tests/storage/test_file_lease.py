"""Real process exclusion and crash/fork cleanup for caller-owned mutation leases."""

import os
import subprocess
import sys

import pytest

from alphacore.storage import FileLease, LeaseBusyError


def test_independent_same_process_owners_conflict_and_release_keeps_inode(tmp_path):
    path = tmp_path / ".writer.lock"
    with FileLease.acquire(path) as owner:
        inode = path.stat().st_ino
        with pytest.raises(LeaseBusyError):
            FileLease.acquire(path)
    owner.close()
    assert owner.closed
    with pytest.raises(RuntimeError, match="closed"):
        owner.__enter__()
    with FileLease.acquire(path):
        assert path.stat().st_ino == inode


def test_independent_process_conflicts_then_acquires_after_release(tmp_path):
    path = tmp_path / ".writer.lock"
    script = """
import sys
from pathlib import Path
from alphacore.storage import FileLease, LeaseBusyError
try:
    with FileLease.acquire(Path(sys.argv[1])):
        print('acquired')
except LeaseBusyError:
    print('busy')
"""
    with FileLease.acquire(path):
        result = subprocess.run(
            [sys.executable, "-c", script, str(path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        assert result.stdout.strip() == "busy"
    result = subprocess.run(
        [sys.executable, "-c", script, str(path)],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert result.stdout.strip() == "acquired"


def test_crashed_owner_does_not_require_stale_lock_deletion(tmp_path):
    path = tmp_path / ".writer.lock"
    script = """
import os, sys
from pathlib import Path
from alphacore.storage import FileLease
owner = FileLease.acquire(Path(sys.argv[1]))
os._exit(7)
"""
    result = subprocess.run([sys.executable, "-c", script, str(path)], timeout=10)
    assert result.returncode == 7
    inode = path.stat().st_ino
    with FileLease.acquire(path):
        assert path.stat().st_ino == inode


def test_fork_child_drops_inherited_ownership_without_unlocking_parent(tmp_path):
    script = """
import os, sys
from pathlib import Path
from alphacore.storage import FileLease, LeaseBusyError
path = Path(sys.argv[1])
owner = FileLease.acquire(path)
ready_r, ready_w = os.pipe()
release_r, release_w = os.pipe()
pid = os.fork()
if pid == 0:
    os.close(ready_r)
    os.close(release_w)
    assert owner.closed
    owner.close()
    try:
        FileLease.acquire(path)
    except LeaseBusyError:
        os.write(ready_w, b'1')
    else:
        os._exit(2)
    os.read(release_r, 1)
    os._exit(0)
os.close(ready_w)
os.close(release_r)
assert os.read(ready_r, 1) == b'1'
owner.close()
# The child is still alive: an inherited descriptor must not retain the lock.
with FileLease.acquire(path):
    pass
os.write(release_w, b'1')
assert os.waitpid(pid, 0)[1] == 0
"""
    subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / ".writer.lock")],
        timeout=10,
        check=True,
    )


def test_exception_releases_lease(tmp_path):
    path = tmp_path / ".writer.lock"
    with pytest.raises(ValueError, match="failure"):
        with FileLease.acquire(path):
            raise ValueError("failure")
    with FileLease.acquire(path):
        pass


def test_exec_child_cannot_retain_parent_lease(tmp_path):
    path = tmp_path / ".writer.lock"
    owner = FileLease.acquire(path)
    child = subprocess.Popen(
        [sys.executable, "-c", "import sys; print('ready', flush=True); sys.stdin.read(1)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        close_fds=False,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "ready"
        owner.close()
        # The process is alive and did not explicitly close inherited fds.
        with FileLease.acquire(path):
            pass
        child.communicate("x", timeout=10)
        assert child.returncode == 0
    finally:
        owner.close()
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=10)


def test_symlinks_fifo_and_directory_are_refused(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(actual, target_is_directory=True)
    with pytest.raises(OSError):
        FileLease.acquire(linked / ".writer.lock")
    target = actual / "target"
    target.write_text("unchanged")
    link = actual / "link"
    link.symlink_to(target)
    with pytest.raises(OSError):
        FileLease.acquire(link)
    fifo = actual / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(ValueError, match="regular"):
        FileLease.acquire(fifo)
    with pytest.raises(OSError):
        FileLease.acquire(actual)
    assert target.read_text() == "unchanged"


def test_missing_parent_is_not_created(tmp_path):
    with pytest.raises(FileNotFoundError):
        FileLease.acquire(tmp_path / "missing" / ".writer.lock")
    assert not (tmp_path / "missing").exists()
