"""Private allocation owner that survives a serving controller restart."""

import asyncio
import os
import signal
import sys
from pathlib import Path

import psutil

from .backends import ProcessResource
from .persistent import SCHEMA, lock_file, private_directory, read_record, write_record


async def supervise(directory):
    directory = private_directory(directory)
    lock = lock_file(directory / "launch.lock", blocking=True)
    resource = None
    owns_attempt = False
    status = {
        "state": "starting",
        "supervisor": {"pid": os.getpid(), "created": psutil.Process().create_time()},
    }
    try:
        launch = read_record(directory / "launch.json")
        if launch.get("schema") != SCHEMA or launch["boot_time"] != psutil.boot_time():
            raise ValueError("invalid or obsolete launch receipt")
        status_path = directory / "status.json"
        if status_path.exists():
            previous = read_record(status_path)
            if previous["state"] == "released":
                return
            raise RuntimeError("allocation already attempted; refusing supervisor replay")
        if (directory / "stop.json").exists():
            write_record(
                directory / "status.json", {"state": "released", "reason": "before-launch"}
            )
            return
        # Publish ownership before allocation, so recovery never confuses an
        # abandoned allocation with one that has not started.
        owns_attempt = True
        write_record(directory / "status.json", status)

        def stop(*_args):
            write_record(directory / "stop.json", {"schema": SCHEMA, "desired": "stopped"})

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        resource = ProcessResource(**launch["spec"])
        await resource.allocate()
        engine = psutil.Process(resource.process.pid)
        status.update(state="running", engine={"pid": engine.pid, "created": engine.create_time()})
        write_record(directory / "status.json", status)
        while not (directory / "stop.json").exists():
            # Observing an exited leader must never reap it before group cleanup.
            if engine.status() == psutil.STATUS_ZOMBIE:
                break
            await asyncio.sleep(0.05)
    finally:
        try:
            if resource is not None:
                # Retain the supervisor/anchor on cleanup failure. A new controller
                # can retry stop intent; it must not take over a numeric PID.
                while True:
                    try:
                        await resource.release()
                        break
                    except Exception as exc:
                        status.update(state="cleanup_failed", error=type(exc).__name__)
                        write_record(directory / "status.json", status)
                        await asyncio.sleep(0.1)
            if owns_attempt:
                status.update(state="released")
                write_record(directory / "status.json", status)
        finally:
            os.close(lock)


if __name__ == "__main__":
    asyncio.run(supervise(Path(sys.argv[1])))
