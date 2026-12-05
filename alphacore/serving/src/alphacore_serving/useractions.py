"""Local users' actions on the pool (such as asking for GPUs) over a Unix socket.

The kernel identifies each connecting user, so no key is needed. The
gateway validates the message and runs the operator's command one action at a time:
`command + [action, user]` with the message as JSON on stdin. The command decides
and performs the action and prints one JSON object, which goes back to the user;
by convention `{"ok": bool, "lines": [...]}` plus any details.
"""

import asyncio
import ctypes
import errno
import json
import logging
import math
import os
import pwd
import socket
import struct
import sys
from dataclasses import dataclass

from .unixsocket import validate_socket_path

log = logging.getLogger(__name__)
ACTIONS = frozenset({"request", "release", "mine"})
MAX_MESSAGE_BYTES = 4096
MAX_REASON_CHARS = 200


@dataclass(frozen=True)
class ActionSettings:
    socket: str
    command: tuple[str, ...]
    timeout_seconds: float = 120.0
    default_minutes: int = 10
    max_minutes: int = 30
    max_gpus: int = 8

    def __post_init__(self):
        if not self.socket or not self.command:
            raise ValueError("user actions need a socket path and a command")
        validate_socket_path(self.socket)
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("action timeout must be positive and finite")
        if not 1 <= self.default_minutes <= self.max_minutes or self.max_gpus < 1:
            raise ValueError("action limits must be positive with default <= max minutes")


def _peer_uid(connection: socket.socket) -> int:
    if sys.platform == "darwin":
        # Use the Darwin libc API so the xucred layout stays with the OS.
        getpeereid = ctypes.CDLL(None, use_errno=True).getpeereid
        getpeereid.argtypes = [
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        getpeereid.restype = ctypes.c_int
        uid, gid = ctypes.c_uint32(), ctypes.c_uint32()
        if getpeereid(connection.fileno(), ctypes.byref(uid), ctypes.byref(gid)) != 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        return uid.value
    if hasattr(socket, "SO_PEERCRED"):
        layout = struct.Struct("iII")
        credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, layout.size)
        return layout.unpack(credentials)[1]
    raise OSError(errno.ENOTSUP, "Unix socket peer credentials are unavailable")


def peer_user(connection: socket.socket) -> str:
    """The login name of the process on the other end of a Unix socket."""
    uid = _peer_uid(connection)
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def validate(message, settings: ActionSettings) -> dict:
    """The checked action message, or ValueError with a reason the user can act on."""
    if not isinstance(message, dict) or message.get("action") not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(sorted(ACTIONS))}")
    action = message["action"]
    if action == "mine":
        return {"action": action}
    if action == "release":
        gpus = message.get("gpus", [])
        if not isinstance(gpus, list) or not all(
            isinstance(index, int) and index >= 0 for index in gpus
        ):
            raise ValueError("gpus must be a list of GPU indices")
        return {"action": action, "gpus": sorted(set(gpus))}
    count = message.get("count")
    minutes = message.get("minutes", settings.default_minutes)
    reason = message.get("reason")
    if not isinstance(count, int) or not 1 <= count <= settings.max_gpus:
        raise ValueError(f"count must be between 1 and {settings.max_gpus}")
    if not isinstance(minutes, int) or not 1 <= minutes <= settings.max_minutes:
        raise ValueError(f"minutes must be between 1 and {settings.max_minutes}")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("a reason is required")
    if len(reason) > MAX_REASON_CHARS:
        raise ValueError(f"the reason must be at most {MAX_REASON_CHARS} characters")
    return {"action": action, "count": count, "minutes": minutes, "reason": reason.strip()}


class ActionServer:
    def __init__(self, settings: ActionSettings):
        self.settings = settings
        self._server = None
        self._inode = None
        self._lock = asyncio.Lock()

    async def start(self):
        path = self.settings.socket
        try:
            os.unlink(path)  # A previous gateway generation's socket; it hands over here.
        except FileNotFoundError:
            pass
        self._server = await asyncio.start_unix_server(self._handle, path)
        os.chmod(path, 0o666)  # Every local user may ask; the kernel tells who asked.
        self._inode = os.stat(path).st_ino

    async def close(self):
        if self._server is None:
            return
        self._server.close()
        await self._server.wait_closed()
        try:
            # Leave a successor's socket at the same path in place.
            if os.stat(self.settings.socket).st_ino == self._inode:
                os.unlink(self.settings.socket)
        except FileNotFoundError:
            pass
        self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            # A name lookup may query a directory service: keep it off the event loop.
            user = await asyncio.to_thread(peer_user, writer.get_extra_info("socket"))
            try:
                line = await asyncio.wait_for(reader.readline(), 10)
                if len(line) > MAX_MESSAGE_BYTES:
                    raise ValueError("message too long")
                message = validate(json.loads(line), self.settings)
            except (ValueError, asyncio.TimeoutError) as error:
                reply = {"ok": False, "lines": [f"invalid request: {error}"]}
            else:
                reply = await self._serialized(user, message)
            writer.write((json.dumps(reply) + "\n").encode())
            await writer.drain()
        except (ConnectionError, OSError) as error:
            log.debug("user action connection failed: %r", error)
        finally:
            writer.close()

    async def _serialized(self, user: str, message: dict) -> dict:
        """One action at a time on this host; give up waiting after one action's timeout."""
        try:
            await asyncio.wait_for(self._lock.acquire(), self.settings.timeout_seconds)
        except asyncio.TimeoutError:
            return {"ok": False, "lines": ["the pool is busy with other requests; try again"]}
        try:
            return await self._run(user, message)
        finally:
            self._lock.release()

    async def _run(self, user: str, message: dict) -> dict:
        try:
            process = await asyncio.create_subprocess_exec(
                *self.settings.command,
                message["action"],
                user,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as error:
            log.error("user action command cannot start: %r", error)
            return {"ok": False, "lines": ["the pool could not handle this; ask the operator"]}
        try:
            output, error = await asyncio.wait_for(
                process.communicate(json.dumps(message).encode()), self.settings.timeout_seconds
            )
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            log.error("user action %s for %s timed out", message["action"], user)
            return {"ok": False, "lines": ["the pool did not answer in time; ask the operator"]}
        log.info("user action %s by %s exited %s", message["action"], user, process.returncode)
        try:
            reply = json.loads(output)
            if not isinstance(reply, dict):
                raise ValueError("reply is not an object")
        except ValueError:
            log.error("user action command failed (%s): %s", process.returncode, error[-500:])
            return {"ok": False, "lines": ["the pool could not handle this; ask the operator"]}
        return reply
