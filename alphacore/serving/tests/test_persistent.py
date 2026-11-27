"""Real controller death and process ownership; HTTP readiness uses fixtures."""

import asyncio
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import psutil
import pytest
from alphacore_serving.control import Controller
from alphacore_serving.persistent import SupervisedProcessResource, read_record, write_record
from alphacore_serving.pool import ModelIdentity, Pool, Replica, Tenant

MODEL = ModelIdentity("fixture", "fixed-weights", "python-fixture")


def test_allocation_waits_for_published_starting_state(tmp_path, monkeypatch):
    from alphacore_serving import persistent

    async def check():
        target = SupervisedProcessResource(
            tmp_path / "allocation", [sys.executable, "-c", "pass"], log_path=tmp_path / "log"
        )
        target.prepare()

        def launching(*args, **kwargs):
            write_record(target.directory / "status.json", {"state": "starting"})
            return SimpleNamespace(poll=lambda: None)

        monkeypatch.setattr(persistent.subprocess, "Popen", launching)

        async def finish_startup():
            await asyncio.sleep(0.06)
            write_record(target.directory / "status.json", {"state": "running"})

        startup = asyncio.create_task(finish_startup())
        await asyncio.wait_for(target.allocate(), 1)
        assert startup.done()
        assert read_record(target.directory / "status.json")["state"] == "running"

    asyncio.run(check())


def pool():
    return Pool({"a": Tenant()})


def client():
    return httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"data": [{"id": "fixture"}], "model": "fixture"}
            )
        )
    )


def resource(controller, tmp_path, name="allocation", argv=None):
    return SupervisedProcessResource(
        controller.journal.resources / name,
        argv or [sys.executable, "-c", "import time; time.sleep(60)"],
        log_path=tmp_path / f"{name}.log",
        stop_seconds=0.2,
    )


def wait_for(path, timeout=10):
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() >= deadline:
            raise TimeoutError(path)
        time.sleep(0.02)


def test_crashed_controller_reclaims_real_family_and_preserves_external(tmp_path):
    root, ready, descendant = (tmp_path / name for name in ("journal", "ready", "descendant"))
    code = """
import asyncio,sys
from pathlib import Path
import httpx
from alphacore_serving.control import Controller
from alphacore_serving.persistent import SupervisedProcessResource
from alphacore_serving.pool import Pool,Tenant,Replica,ModelIdentity
async def main():
    root,ready,descendant=map(Path,sys.argv[1:])
    def respond(request):
        return httpx.Response(200,json={'data':[{'id':'fixture'}],'model':'fixture'})
    transport=httpx.MockTransport(respond)
    async with httpx.AsyncClient(transport=transport) as client:
        controller=Controller(Pool({'a':Tenant()}),client,journal=root)
        engine=("import os,signal,time; from pathlib import Path; child=os.fork(); "
                "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                "Path(%r).write_text(str(os.getpid())) if child==0 else None; "
                "time.sleep(60)") % str(descendant)
        resource=SupervisedProcessResource(controller.journal.resources/'owned',[sys.executable,'-c',engine],log_path=root.parent/'engine.log',stop_seconds=0.2)
        await controller.join(Replica('r','http://fixture/v1',ModelIdentity('fixture','fixed-weights','python-fixture')),resource)
        ready.write_text('ready')
        await asyncio.sleep(60)
asyncio.run(main())
"""
    external = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"])
    owner_process = subprocess.Popen(
        [sys.executable, "-c", code, str(root), str(ready), str(descendant)]
    )
    try:
        wait_for(ready)
        wait_for(descendant)
        status = read_record(root / "resources/owned/status.json")
        engine = psutil.Process(status["engine"]["pid"])
        child = psutil.Process(int(descendant.read_text()))
        owner_process.kill()
        owner_process.wait(timeout=5)

        async def recover():
            async with client() as http:
                owner = Controller(pool(), http, journal=root)
                with pytest.raises(RuntimeError, match="recover"):
                    await owner.join(
                        Replica("new", "http://fixture/v1", MODEL), resource(owner, tmp_path)
                    )
                await owner.recover()
                assert not owner.pool.replicas and not owner.journal.entries
                owner.close()

        asyncio.run(recover())
        assert not engine.is_running() or engine.status() == psutil.STATUS_ZOMBIE
        assert not child.is_running() or child.status() == psutil.STATUS_ZOMBIE
        assert external.poll() is None
    finally:
        if owner_process.poll() is None:
            owner_process.kill()
            owner_process.wait(timeout=5)
        external.terminate()
        external.wait(timeout=5)


def test_recovery_before_launch_blocks_late_supervisor(tmp_path):
    async def check():
        async with client() as http:
            owner = Controller(pool(), http, journal=tmp_path / "journal")
            target = resource(
                owner,
                tmp_path,
                argv=[sys.executable, "-c", "raise AssertionError('must not launch')"],
            )
            owner.journal.add(Replica("r", "http://fixture/v1", MODEL), target)
            os.close(owner.journal._lock)
            recovered = Controller(pool(), http, journal=tmp_path / "journal")
            await recovered.recover()
            late = subprocess.run(
                [sys.executable, "-m", "alphacore_serving._supervisor", str(target.directory)],
                timeout=5,
            )
            assert late.returncode == 0
            assert not (tmp_path / "allocation.log").exists()
            recovered.close()

    asyncio.run(check())


def test_lost_or_reused_owner_never_adopts_external_pid(tmp_path):
    async def check():
        async with client() as http:
            owner = Controller(pool(), http, journal=tmp_path / "journal")
            target = resource(owner, tmp_path)
            owner.journal.add(Replica("r", "http://fixture/v1", MODEL), target)
            write_record(
                target.directory / "status.json",
                {
                    "state": "running",
                    "supervisor": {"pid": os.getpid(), "created": 0},
                    "engine": {"pid": os.getpid(), "created": 0},
                },
            )
            os.close(owner.journal._lock)
            recovered = Controller(pool(), http, journal=tmp_path / "journal")
            try:
                with pytest.raises(RuntimeError, match="no PID adoption"):
                    await recovered.recover()
                assert recovered.journal.entries["r"]["state"] == "draining"
                assert recovered.pool.replicas["r"].state == "draining"
            finally:
                os.close(recovered.journal._lock)

    asyncio.run(check())


def test_supervisor_cannot_replay_or_erase_abandoned_allocation(tmp_path):
    async def check():
        async with client() as http:
            owner = Controller(pool(), http, journal=tmp_path / "journal")
            target = resource(owner, tmp_path)
            owner.journal.add(Replica("r", "http://fixture/v1", MODEL), target)
            previous = {"state": "running", "supervisor": {"pid": os.getpid(), "created": 0}}
            write_record(target.directory / "status.json", previous)
            try:
                attempt = subprocess.run(
                    [sys.executable, "-m", "alphacore_serving._supervisor", str(target.directory)],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                assert attempt.returncode != 0 and "refusing supervisor replay" in attempt.stderr
                assert read_record(target.directory / "status.json") == previous
                assert not (tmp_path / "allocation.log").exists()
                with pytest.raises(ValueError, match="already attempted"):
                    await target.allocate()
            finally:
                os.close(owner.journal._lock)

    asyncio.run(check())


@pytest.mark.parametrize("failure", ["spawn", "readiness", "cancel"])
def test_failed_or_cancelled_join_releases_allocation(tmp_path, failure):
    async def check():
        def unavailable(request):
            raise httpx.ConnectError("not ready")

        async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable)) as http:
            owner = Controller(pool(), http, journal=tmp_path / "journal")
            target = resource(
                owner, tmp_path, argv=["/definitely/missing/engine"] if failure == "spawn" else None
            )
            task = asyncio.create_task(
                owner.join(Replica("r", "http://fixture/v1", MODEL), target, timeout=0.3)
            )
            if failure == "cancel":
                while not (target.directory / "status.json").exists():
                    await asyncio.sleep(0.01)
                task.cancel()
            with pytest.raises((RuntimeError, asyncio.TimeoutError, asyncio.CancelledError)):
                await task
            assert not owner.journal.entries and not owner.pool.replicas
            assert read_record(target.directory / "status.json")["state"] == "released"
            owner.close()

    asyncio.run(check())


def test_exclusive_journal_and_drain_timeout_preserve_stream(tmp_path):
    async def check():
        async with client() as http:
            owner = Controller(pool(), http, journal=tmp_path / "journal")
            with pytest.raises(RuntimeError, match="another controller"):
                Controller(pool(), http, journal=tmp_path / "journal")
            target = resource(owner, tmp_path)
            await owner.join(Replica("r", "http://fixture/v1", MODEL), target)
            lease = await owner.pool.acquire("a", MODEL, asyncio.get_running_loop().time() + 2)
            with pytest.raises(asyncio.TimeoutError):
                await owner.remove("r", timeout=0.01)
            assert read_record(target.directory / "status.json")["state"] == "running"
            assert owner.journal.entries["r"]["state"] == "draining"
            owner.pool.release("a", lease)
            await owner.reconcile(desired=set())
            owner.close()

    asyncio.run(check())


def test_failed_release_retains_receipt_for_new_controller(tmp_path, monkeypatch):
    async def check():
        async with client() as http:
            owner = Controller(pool(), http, journal=tmp_path / "journal")
            target = resource(owner, tmp_path)
            await owner.join(Replica("r", "http://fixture/v1", MODEL), target)

            async def fail_release():
                raise OSError("constructed cleanup failure")

            monkeypatch.setattr(target, "release", fail_release)
            with pytest.raises(OSError, match="cleanup failure"):
                await owner.remove("r")
            assert owner.journal.entries["r"]["state"] == "draining"
            os.close(owner.journal._lock)
            recovered = Controller(pool(), http, journal=tmp_path / "journal")
            await recovered.recover()
            assert not recovered.journal.entries
            assert read_record(target.directory / "status.json")["state"] == "released"
            recovered.close()

    asyncio.run(check())


def test_failed_journal_transition_still_cleans_engine(tmp_path, monkeypatch):
    from alphacore_serving import persistent

    original = persistent.write_record

    def fail_ready(path, value):
        if path.name == "registry.json" and any(
            row["state"] == "ready" for row in value["replicas"].values()
        ):
            raise OSError("constructed disk failure")
        return original(path, value)

    async def check():
        async with client() as http:
            owner = Controller(pool(), http, journal=tmp_path / "journal")
            target = resource(owner, tmp_path)
            monkeypatch.setattr(persistent, "write_record", fail_ready)
            with pytest.raises(OSError, match="disk failure"):
                await owner.join(Replica("r", "http://fixture/v1", MODEL), target)
            assert not owner.journal.entries and not owner.pool.replicas
            assert read_record(target.directory / "status.json")["state"] == "released"
            owner.close()
            owner.close()  # Never close a reused descriptor on a repeated shutdown.

    asyncio.run(check())


def test_journal_refuses_symlink_or_shared_directory(tmp_path):
    async def check():
        async with client() as http:
            shared = tmp_path / "shared"
            shared.mkdir(mode=0o755)
            with pytest.raises(ValueError, match="private directory"):
                Controller(pool(), http, journal=shared)
            link = tmp_path / "link"
            link.symlink_to(shared, target_is_directory=True)
            with pytest.raises(ValueError, match="private directory"):
                Controller(pool(), http, journal=link)

    asyncio.run(check())


@pytest.mark.parametrize("state,active", [("ready", 0), ("loading", 1)])
def test_invalid_initial_replica_has_no_durable_side_effects(tmp_path, state, active):
    async def check():
        async with client() as http:
            owner = Controller(pool(), http, journal=tmp_path / "journal")
            target = resource(owner, tmp_path)
            replica = Replica("r", "http://fixture/v1", MODEL, state=state, active=active)
            with pytest.raises(ValueError, match="must start loading"):
                await owner.join(replica, target)
            assert not owner.journal.entries and not owner.pool.replicas
            assert not target.directory.exists()
            owner.close()

    asyncio.run(check())
