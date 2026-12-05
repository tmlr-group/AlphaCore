import asyncio
import getpass
import json
import socket
import sys

import pytest
from alphacore_serving.useractions import ActionServer, ActionSettings, validate

SETTINGS = ActionSettings(socket="/unused", command=("x",))


def test_messages_are_validated_with_limits_users_can_act_on():
    assert validate({"action": "mine", "extra": 1}, SETTINGS) == {"action": "mine"}
    assert validate({"action": "release", "gpus": [3, 1, 3]}, SETTINGS)["gpus"] == [1, 3]
    request = validate({"action": "request", "count": 2, "reason": " eval "}, SETTINGS)
    assert request == {"action": "request", "count": 2, "minutes": 10, "reason": "eval"}
    for message, error in [
        ({"action": "drop"}, "action must be"),
        ({"action": "request", "count": 0, "reason": "x"}, "count"),
        ({"action": "request", "count": 9, "reason": "x"}, "count"),
        ({"action": "request", "count": 1, "minutes": 31, "reason": "x"}, "minutes"),
        ({"action": "request", "count": 1, "reason": "  "}, "reason"),
        ({"action": "request", "count": 1, "reason": "x" * 201}, "200"),
        ({"action": "release", "gpus": ["1"]}, "indices"),
    ]:
        with pytest.raises(ValueError, match=error):
            validate(message, SETTINGS)
    with pytest.raises(ValueError):
        ActionSettings(socket="/s", command=("x",), default_minutes=40)


COMMAND = """
import json, sys, time
message = json.load(sys.stdin)
time.sleep(0.2)  # Overlapping actions would interleave in the log below.
with open(sys.argv[1], "a") as log:
    log.write(f"start {sys.argv[3]} {sys.argv[2]}\\n")
    log.write(f"end {sys.argv[3]}\\n")
print(json.dumps({"ok": True, "lines": [f"{sys.argv[3]} {message['action']}"]}))
"""


def test_server_identifies_the_user_and_runs_one_action_at_a_time(socket_dir):
    tmp_path = socket_dir

    async def check():
        script = tmp_path / "command.py"
        script.write_text(COMMAND)
        log = tmp_path / "log"
        path = str(tmp_path / "qpool.sock")
        settings = ActionSettings(
            socket=path, command=(sys.executable, str(script), str(log)), timeout_seconds=10
        )
        server = ActionServer(settings)
        await server.start()

        async def ask(message):
            reader, writer = await asyncio.open_unix_connection(path)
            writer.write((json.dumps(message) + "\n").encode())
            await writer.drain()
            reply = json.loads(await reader.readline())
            writer.close()
            return reply

        try:
            user = getpass.getuser()
            replies = await asyncio.gather(
                ask({"action": "mine"}),
                ask({"action": "request", "count": 1, "reason": "eval"}),
                ask({"action": "request", "count": 0, "reason": "eval"}),
            )
            assert replies[0] == {"ok": True, "lines": [f"{user} mine"]}
            assert replies[1]["lines"] == [f"{user} request"]
            assert replies[2]["ok"] is False and "count" in replies[2]["lines"][0]
            lines = log.read_text().split("\n")[:-1]
            assert [line.split()[0] for line in lines] == ["start", "end", "start", "end"]
            successor = ActionServer(settings)
            await successor.start()  # A new gateway generation takes the path over.
            await server.close()
            assert (await ask({"action": "mine"}))["ok"] is True
            await successor.close()
            with pytest.raises(OSError):
                socket.socket(socket.AF_UNIX).connect(path)
        finally:
            await server.close()

    asyncio.run(check())


def test_a_failing_command_gives_the_user_a_short_answer(socket_dir):
    tmp_path = socket_dir

    async def check():
        path = str(tmp_path / "s.sock")
        for command in [("/nonexistent/pool-gpus",), (sys.executable, "-c", "print('oops')")]:
            server = ActionServer(ActionSettings(socket=path, command=command))
            await server.start()
            reader, writer = await asyncio.open_unix_connection(path)
            writer.write(b'{"action": "mine"}\n')
            reply = json.loads(await reader.readline())
            writer.close()
            await server.close()
            assert reply == {
                "ok": False,
                "lines": ["the pool could not handle this; ask the operator"],
            }

    asyncio.run(check())
