"""Real owned process cleanup and hostile registry inputs, independent of sandboxes."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from alphacore import process

SCHEMA = "fixture.owned-process.v1"


@pytest.fixture
def registry(tmp_path):
    return process.control_directory(tmp_path / "registry", create=True)


@pytest.fixture
def child():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        yield child
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)


def test_registry_preserves_owner_schema_and_exact_identity(registry, child):
    captured = psutil.Process(child.pid)
    record = process.register_process(registry, captured, schema=SCHEMA)
    assert process.read_process_record(record, schema=SCHEMA) == {
        "schema": SCHEMA,
        "pid": child.pid,
        "created": captured.create_time(),
    }
    assert record.stat().st_mode & 0o777 == 0o600
    assert registry.stat().st_mode & 0o777 == 0o700
    result = process.cleanup_processes(registry, schema=SCHEMA)
    child.wait(timeout=5)
    assert result == {"records_removed": 1, "terminated_pids": [child.pid]}
    assert not record.exists()


@pytest.mark.parametrize("operation", ["fsync", "replace"])
def test_failed_registration_removes_incomplete_record(registry, monkeypatch, operation):
    def fail(*args):
        raise OSError("constructed publication failure")

    with monkeypatch.context() as patch:
        patch.setattr(process.os, operation, fail)
        with pytest.raises(OSError, match="publication failure"):
            process.register_process(registry, psutil.Process(), schema=SCHEMA)

    assert list(registry.iterdir()) == []


def test_failed_directory_sync_keeps_published_record(registry, child, monkeypatch):
    def fail(_):
        raise OSError("constructed directory sync failure")

    with monkeypatch.context() as patch:
        patch.setattr(process, "sync_directory", fail)
        with pytest.raises(OSError, match="directory sync failure"):
            process.register_process(registry, psutil.Process(child.pid), schema=SCHEMA)

    (record,) = registry.iterdir()
    assert process.read_process_record(record, schema=SCHEMA)["pid"] == child.pid
    assert process.cleanup_processes(registry, schema=SCHEMA)["terminated_pids"] == [child.pid]


def test_stale_identity_does_not_signal_reused_pid(registry, child):
    record = process.register_process(registry, psutil.Process(child.pid), schema=SCHEMA)
    payload = json.loads(record.read_text())
    payload["created"] += 1
    record.write_text(json.dumps(payload))
    assert process.cleanup_processes(registry, schema=SCHEMA) == {
        "records_removed": 1,
        "terminated_pids": [],
    }
    assert child.poll() is None


def test_failed_cleanup_retains_record_for_retry(registry, child, monkeypatch):
    record = process.register_process(registry, psutil.Process(child.pid), schema=SCHEMA)

    def fail(*args, **kwargs):
        raise process.OwnedProcessError("constructed failed termination")

    monkeypatch.setattr(process, "stop_process", fail)
    with pytest.raises(process.OwnedProcessError, match="failed termination"):
        process.cleanup_processes(registry, schema=SCHEMA)
    assert record.exists() and child.poll() is None


def test_controller_identity_is_rejected_before_signaling(registry):
    record = process.register_process(registry, psutil.Process(), schema=SCHEMA)
    with pytest.raises(process.OwnedProcessError, match="cleanup controller"):
        process.cleanup_processes(registry, schema=SCHEMA)
    assert record.exists()


@pytest.mark.parametrize("mutation", ["schema", "extra", "bool_pid", "nan_time", "zero_time"])
def test_malformed_identity_is_not_cleanup_authority(registry, mutation):
    record = process.register_process(registry, psutil.Process(), schema=SCHEMA)
    payload = json.loads(record.read_text())
    if mutation == "schema":
        payload["schema"] = "foreign.v1"
    elif mutation == "extra":
        payload["command"] = "kill"
    elif mutation == "bool_pid":
        payload["pid"] = True
    elif mutation == "nan_time":
        payload["created"] = float("nan")
    else:
        payload["created"] = 0
    record.write_text(json.dumps(payload))
    with pytest.raises(process.OwnedProcessError, match="Invalid process registry identity"):
        process.read_process_record(record, schema=SCHEMA)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "public", "oversized", "fifo"])
def test_unsafe_record_is_rejected_without_blocking(registry, kind):
    record = process.register_process(registry, psutil.Process(), schema=SCHEMA)
    if kind == "symlink":
        target = registry / "target"
        record.rename(target)
        record.symlink_to(target)
    elif kind == "hardlink":
        os.link(record, registry / "other-link")
    elif kind == "public":
        record.chmod(0o644)
    elif kind == "oversized":
        record.write_text(" " * 4097)
    else:
        record.unlink()
        os.mkfifo(record, mode=0o600)
    with pytest.raises(process.OwnedProcessError, match="registry record"):
        process.read_process_record(record, schema=SCHEMA)


def test_private_directory_refuses_links_and_public_permissions(tmp_path):
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(process.OwnedProcessError, match="owned private directory"):
        process.control_directory(link, create=False)
    target.chmod(0o755)
    with pytest.raises(process.OwnedProcessError, match="owned private directory"):
        process.control_directory(target, create=False)
    with pytest.raises(process.OwnedProcessError, match="absolute"):
        process.control_directory(Path("relative"), create=True)


def test_missing_registry_and_unrelated_files_are_preserved(tmp_path, registry):
    assert process.cleanup_processes(tmp_path / "missing", schema=SCHEMA) == {
        "records_removed": 0,
        "terminated_pids": [],
    }
    note = registry / "owner-note.txt"
    note.write_text("retain")
    assert process.cleanup_processes(registry, schema=SCHEMA)["records_removed"] == 0
    assert note.read_text() == "retain"


def test_caller_exception_identity_is_preserved_through_cleanup(registry):
    class DomainRuntimeError(RuntimeError):
        pass

    record = process.register_process(registry, psutil.Process(), schema=SCHEMA)
    with pytest.raises(DomainRuntimeError, match="cleanup controller"):
        process.cleanup_processes(registry, schema=SCHEMA, error_type=DomainRuntimeError)
    record.chmod(0o644)
    with pytest.raises(DomainRuntimeError, match="Unsafe"):
        process.cleanup_processes(registry, schema=SCHEMA, error_type=DomainRuntimeError)


def test_registered_detached_child_is_reaped_after_owner_sigkill(registry, tmp_path):
    state = tmp_path / "ready.json"
    script = """
import json, subprocess, sys, time
from pathlib import Path
import psutil
from alphacore.process import register_process
child = subprocess.Popen(
    [sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True
)
register_process(Path(sys.argv[1]), psutil.Process(child.pid), schema=sys.argv[3])
identity = {'pid': child.pid, 'created': psutil.Process(child.pid).create_time()}
Path(sys.argv[2]).write_text(json.dumps(identity))
time.sleep(60)
"""
    owner = subprocess.Popen([sys.executable, "-c", script, str(registry), str(state), SCHEMA])
    try:
        deadline = time.monotonic() + 10
        while not state.exists():
            assert owner.poll() is None
            if time.monotonic() > deadline:
                pytest.fail("Owner did not register its detached child")
            time.sleep(0.01)
        captured = json.loads(state.read_text())
        assert os.getsid(captured["pid"]) != os.getsid(owner.pid)
        owner.kill()
        owner.wait(timeout=5)
        result = process.cleanup_processes(registry, schema=SCHEMA)
        assert result["terminated_pids"] == [captured["pid"]]
        assert not any(registry.glob("*.json"))
    finally:
        if owner.poll() is None:
            owner.kill()
        owner.wait(timeout=5)
        process.cleanup_processes(registry, schema=SCHEMA)
