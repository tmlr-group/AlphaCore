import asyncio
import json
import re
import socket
import sys
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from alphacore_serving import qpool
from alphacore_serving.gateway import create_app
from alphacore_serving.hoststatus import GpuSampler, HostStatus, StatusSettings, _port_argument
from alphacore_serving.pool import ModelIdentity, Pool, Replica, Tenant
from alphacore_serving.service import add_key, load_config, serve
from alphacore_serving.useractions import ActionServer, ActionSettings

MODEL = ModelIdentity("model", "weights-sha", "runtime-pin")
METRICS = """vllm:num_requests_running{engine="0"} 3.0
vllm:num_requests_waiting{engine="0"} 2.0
"""


def run(coro):
    return asyncio.run(coro)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Host:
    """Scripted nvidia-smi output, process owners and clock."""

    def __init__(self):
        self.now = 0.0
        self.util = {0: 90, 1: 80, 2: 0, 3: 0}
        self.memory = {0: 30000, 1: 30000, 2: 0, 3: 20000}
        # pid -> (gpu index, MiB, user, --port of an ancestor)
        self.processes = {
            10: (0, 29000, "operator", 19411),
            11: (1, 29000, "operator", 19411),
            20: (3, 12000, "bob", None),
            21: (3, 7000, "carol", 8888),
        }
        self.owner_calls = 0

    def read(self):
        gpus = [
            {
                "index": index,
                "uuid": f"GPU-{index}",
                "util": self.util[index],
                "memory_used_mib": self.memory[index],
                "memory_total_mib": 40960,
            }
            for index in self.util
        ]
        processes = [
            {"gpu_uuid": f"GPU-{gpu}", "pid": pid, "memory_mib": mib}
            for pid, (gpu, mib, _, _) in self.processes.items()
        ]
        return gpus, processes

    def owner(self, pid):
        self.owner_calls += 1
        _, _, user, port = self.processes[pid]
        return user, port

    def sampler(self):
        return GpuSampler(2, 10, read=self.read, owner=self.owner, clock=lambda: self.now)


class Scaler:
    def __init__(self, idle):
        self.idle = idle

    def idle_for(self, uuid):
        return self.idle.get(uuid)


def write_config(tmp_path, **extra):
    add_key(tmp_path / "keys.json", "alice")
    config = {
        "port": 19400,
        "credentials": "keys.json",
        "models": {
            "logical": {"name": "model", "revision": "weights-sha", "runtime": "runtime-pin"}
        },
        "replicas": [
            {"name": "fixed-01", "url": "http://127.0.0.1:19411/v1", "model": "logical"},
            {"name": "auto-23", "url": "http://127.0.0.1:19412/v1", "model": "logical"},
        ],
        "autoscale": {
            "slots": ["auto-23"],
            "launch": ["start", "{name}"],
            "gpus_per_replica": 2,
            "idle_seconds": 600,
            "exclude_gpus": [3],
        },
        **extra,
    }
    (tmp_path / "gateway.json").write_text(json.dumps(config))
    return load_config(tmp_path / "gateway.json")


def test_port_argument_and_status_settings_are_validated():
    assert _port_argument(["vllm", "serve", "m", "--port", "19411"]) == 19411
    assert _port_argument(["python", "--port=8000"]) == 8000
    assert _port_argument(["python", "train.py"]) is None
    StatusSettings("b", (("a", "http://127.0.0.1:1"), ("b", None)))
    with pytest.raises(ValueError, match="include this host"):
        StatusSettings("c", (("a", "http://127.0.0.1:1"),))
    with pytest.raises(ValueError, match="gateway URL"):
        StatusSettings("b", (("a", None), ("b", None)))


def test_sampler_averages_over_the_window_and_resolves_each_process_once():
    host = Host()
    sampler = host.sampler()
    sampler.sample()
    host.now, host.util[0] = 4, 50
    sampler.sample()
    gpu = sampler.gpus()[0]
    assert (gpu["util"], gpu["util_avg"]) == (50, 70)
    host.now, host.util[0] = 12, 10  # The first sample has left the 10 s window.
    sampler.sample()
    assert sampler.gpus()[0]["util_avg"] == 30
    assert host.owner_calls == 4
    del host.processes[20]
    host.processes[30] = (2, 100, "dave", None)
    sampler.sample()
    assert host.owner_calls == 5
    users = {process["user"] for gpu in sampler.gpus() for process in gpu["processes"]}
    assert users == {"operator", "carol", "dave"}


def test_local_report_places_replicas_reservations_and_idle_gpus(tmp_path):
    async def check():
        config = write_config(
            tmp_path,
            reservations={
                "3": {"reason": "robot tests", "by": "operator", "since": "2026-11-17T17:10:00"}
            },
        )
        host = Host()
        sampler = host.sampler()
        sampler.sample()
        pool = Pool({"alice": Tenant(), "bob": Tenant()})
        pool.add(Replica("fixed-01", "http://127.0.0.1:19411/v1", MODEL))
        pool.ready("fixed-01")
        await pool.acquire("alice", MODEL, asyncio.get_running_loop().time() + 5)
        engines = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, text=METRICS))
        )
        settings = StatusSettings("b", (("b", None),))
        status = HostStatus(settings, engines, engines, sampler)
        report = await status.local(config, pool, Scaler({"GPU-2": 420.0}))
        await engines.aclose()
        assert report["replicas"] == [
            {
                "name": "fixed-01",
                "gpus": [0, 1],
                "state": "ready",
                "kind": "fixed",
                "running": 3,
                "waiting": 2,
            }
        ]
        assert report["tenants"] == {"alice": {"active": 1, "queued": 0}}
        gpus = {gpu["index"]: gpu for gpu in report["gpus"]}
        assert gpus[0]["processes"][0]["replica"] == "fixed-01"
        assert gpus[2]["claim_in_seconds"] == 180
        assert gpus[3]["reserved"]["reason"] == "robot tests"
        assert "claim_in_seconds" not in gpus[3] and "port" not in gpus[3]["processes"][0]

    run(check())


def test_draining_note_is_reported_and_true_means_no_note(tmp_path):
    async def check():
        config = write_config(tmp_path)
        assert config.draining == {}
        raw = json.loads((tmp_path / "gateway.json").read_text())
        raw["replicas"][0]["draining"] = {"reason": "upgrade vLLM", "by": "operator"}
        raw["replicas"][1]["draining"] = True
        (tmp_path / "gateway.json").write_text(json.dumps(raw))
        config = load_config(tmp_path / "gateway.json")
        assert config.draining == {
            "fixed-01": {"reason": "upgrade vLLM", "by": "operator"},
            "auto-23": {},
        }
        assert config.routable() == []
        host = Host()
        sampler = host.sampler()
        sampler.sample()
        engines = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(503))
        )
        status = HostStatus(StatusSettings("b", (("b", None),)), engines, engines, sampler)
        report = await status.local(config, Pool({"alice": Tenant()}), None)
        await engines.aclose()
        (replica,) = report["replicas"]
        assert replica["state"] == "draining" and replica["note"]["reason"] == "upgrade vLLM"
        assert (replica["running"], replica["waiting"]) == (None, None)
        raw["replicas"][0]["draining"] = "soon"
        (tmp_path / "gateway.json").write_text(json.dumps(raw))
        with pytest.raises(ValueError, match="note"):
            load_config(tmp_path / "gateway.json")

    run(check())


def test_pool_report_keeps_hosts_in_order_and_last_data_of_unreachable_peers():
    async def check():
        peer_up = {"value": True}

        def peer(request):
            assert request.url.params["scope"] == "local"
            assert "authorization" not in request.headers
            if not peer_up["value"]:
                raise httpx.ConnectError("refused")
            return httpx.Response(
                200, json={"host": "a", "replicas": [], "gpus": [], "tenants": {}}
            )

        peers = httpx.AsyncClient(transport=httpx.MockTransport(peer))
        settings = StatusSettings(
            "b", (("a", "http://127.0.0.1:1"), ("b", None), ("c", "http://127.0.0.1:2"))
        )
        status = HostStatus(settings, peers, peers, Host().sampler())
        local = {"host": "b", "time": "now", "replicas": [], "gpus": [], "tenants": {}}
        report = await status.pool(local)
        assert [host["host"] for host in report["hosts"]] == ["a", "b", "c"]
        assert [host["reachable"] for host in report["hosts"]] == [True, True, True]
        peer_up["value"] = False
        report = await status.pool(local)
        first, _, third = report["hosts"]
        assert first["reachable"] is False and first["age_seconds"] >= 0 and first["gpus"] == []
        assert first["error"] == "ConnectError"
        await peers.aclose()

    run(check())


# Synthetic example, independent of deployed accounts, hosts and capture times.
REPORT = {
    "via": "fixture-node-2",
    "time": "2000-01-02 12:00:05",
    "hosts": [
        {
            "host": "fixture-node-1",
            "reachable": False,
            "error": "ConnectTimeout",
            "age_seconds": 135,
            "replicas": [],
            "tenants": {"fixture-account-2": {"active": 34, "queued": 0}},
            "gpus": [
                {
                    "index": 0,
                    "uuid": "GPU-fixture-1",
                    "util": 88,
                    "util_avg": 85,
                    "memory_used_mib": 56230,
                    "memory_total_mib": 81920,
                    "processes": [{"pid": 1, "user": "fixture-account-1", "memory_mib": 56000}],
                    "reserved": {
                        "reason": "scheduled evaluation",
                        "by": "fixture-account-1",
                        "since": "2000-01-01T11:00:00",
                    },
                },
                {
                    "index": 1,
                    "uuid": "GPU-fixture-2",
                    "util": 0,
                    "util_avg": 0,
                    "memory_used_mib": 0,
                    "memory_total_mib": 81920,
                    "processes": [],
                    "claim_in_seconds": 360,
                },
            ],
        },
        {
            "host": "fixture-node-2",
            "reachable": True,
            "replicas": [
                {
                    "name": "fixture-node-2-gpu01",
                    "gpus": [0, 1],
                    "state": "ready",
                    "kind": "fixed",
                    "running": 7,
                    "waiting": 1,
                },
                {
                    "name": "fixture-node-2-auto-19412",
                    "gpus": [2, 3],
                    "state": "draining",
                    "kind": "auto",
                    "running": 2,
                    "waiting": 0,
                    "note": {
                        "reason": "scheduled upgrade",
                        "by": "fixture-account-1",
                        "since": "2000-01-02T11:50:00",
                    },
                },
            ],
            "tenants": {"fixture-account-3": {"active": 11, "queued": 2}},
            "gpus": [
                {
                    "index": 0,
                    "uuid": "GPU-fixture-3",
                    "util": 97,
                    "util_avg": 91,
                    "memory_used_mib": 38500,
                    "memory_total_mib": 40960,
                    "processes": [
                        {
                            "pid": 2,
                            "user": "fixture-account-1",
                            "memory_mib": 37800,
                            "replica": "fixture-node-2-gpu01",
                        },
                        {"pid": 3, "user": "fixture-account-4", "memory_mib": 600},
                    ],
                },
                {
                    "index": 2,
                    "uuid": "GPU-fixture-4",
                    "util": 31,
                    "util_avg": None,
                    "memory_used_mib": 37700,
                    "memory_total_mib": 40960,
                    "processes": [
                        {
                            "pid": 4,
                            "user": "fixture-account-1",
                            "memory_mib": 37700,
                            "replica": "fixture-node-2-auto-19412",
                        }
                    ],
                },
                {
                    "index": 6,
                    "uuid": "GPU-fixture-5",
                    "util": 45,
                    "util_avg": 50,
                    "memory_used_mib": 31000,
                    "memory_total_mib": 40960,
                    "processes": [
                        {"pid": 5, "user": "fixture-account-3", "memory_mib": 20000},
                        {"pid": 6, "user": "fixture-account-4", "memory_mib": 11000},
                    ],
                    "reserved": {},
                },
            ],
        },
    ],
}


def test_pool_report_sample_uses_synthetic_identity_and_time_fields():
    def check_note(note):
        if note:
            assert re.fullmatch(r"fixture-account-[0-9]+", note["by"])
            assert note["reason"].startswith("scheduled ")
            assert datetime.fromisoformat(note["since"]).year == 2000

    assert re.fullmatch(r"fixture-node-[0-9]+", REPORT["via"])
    assert datetime.fromisoformat(REPORT["time"]).year == 2000
    for host in REPORT["hosts"]:
        assert re.fullmatch(r"fixture-node-[0-9]+", host["host"])
        assert all(re.fullmatch(r"fixture-account-[0-9]+", name) for name in host["tenants"])
        for replica in host["replicas"]:
            assert replica["name"].startswith(host["host"] + "-")
            check_note(replica.get("note"))
        for gpu in host["gpus"]:
            assert re.fullmatch(r"GPU-fixture-[0-9]+", gpu["uuid"])
            assert all(
                re.fullmatch(r"fixture-account-[0-9]+", process["user"])
                for process in gpu["processes"]
            )
            check_note(gpu.get("reserved"))


def test_render_lists_users_replicas_and_what_each_gpu_is_used_for():
    text = qpool.render(REPORT)
    assert "Replicas: 1 draining, 1 ready" in text
    assert "Requests: 9 running and 1 waiting in engines, 2 queued in gateways" in text
    assert "! fixture-node-1 is unreachable (ConnectTimeout); showing data from 2m15s ago" in text
    users = [line.split() for line in text.splitlines()[7:10]]
    assert users == [
        ["fixture-account-2", "34", "0"],
        ["fixture-account-3", "11", "2"],
        ["TOTAL", "45", "2"],
    ]
    assert "REPLICA" not in text and "REPLICA" in qpool.render(REPORT, "pool")
    assert "scheduled upgrade (fixture-account-1, 01-02 11:50)" in qpool.render(REPORT, "pool")
    assert "── fixture-node-1 (unreachable; data from 2m15s ago) ─" in text
    assert "reserved: scheduled evaluation (fixture-account-1, 01-01 11:00)" in text
    assert "users: fixture-account-1 54.7G" in text
    assert "idle; the pool may start a replica here in 6 min" in text
    assert "pool fixture-node-2-gpu01 (fixed, ready)" in text
    assert "also used by: fixture-account-4 0.6G" in text
    assert "draining: scheduled upgrade (fixture-account-1, 01-02 11:50)" in text
    assert (
        "reserved: no reason recorded" in text
        and "users: fixture-account-3 19.5G, fixture-account-4 10.7G" in text
    )
    only = qpool.render(REPORT, "gpu", "fixture-node-2")
    assert "fixture-node-1" not in only and "Replicas:" not in only and "fixture-node-2:6" in only
    assert "unknown host 'x'" in qpool.render(REPORT, "gpu", "x")


def test_gateway_serves_pool_status_only_when_enabled():
    async def check():
        pool = Pool({"alice": Tenant()})
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: None)) as upstream:
            app = create_app(pool, {"logical": MODEL}, {"key": "alice"}, upstream)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://gateway"
            ) as client:
                assert (await client.get("/pool/status")).status_code == 404
                scopes = []

                async def provider(scope):
                    scopes.append(scope)
                    return REPORT

                app.state.pool_status = provider
                assert (await client.get("/pool/status")).json() == REPORT
                assert (
                    await client.get("/pool/status", params={"scope": "local"})
                ).json() == REPORT
                text = await client.get("/pool/status", params={"format": "text", "section": "gpu"})
                assert text.headers["content-type"].startswith("text/plain")
                assert "fixture-node-2:6" in text.text and "USER" not in text.text
                bad = await client.get("/pool/status", params={"format": "text", "section": "x"})
                assert bad.status_code == 400
                assert scopes == ["pool", "local", "pool", "pool"]

    run(check())


def test_qpool_command_prints_text_or_json_and_reports_an_unreachable_gateway(capsys):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(REPORT).encode()
            self.send_response(200 if self.path == "/pool/status" else 404)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        assert qpool.main(["pool", "--url", url]) == 0
        out = capsys.readouterr().out
        assert "USER" in out and "AVG10S" not in out
        assert qpool.main(["--json", "--url", url]) == 0
        assert json.loads(capsys.readouterr().out) == REPORT
    finally:
        server.shutdown()
    assert qpool.main(["--url", url]) == 1
    assert "cannot read" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        qpool.main(["pool", "fixture-node-1"])


def test_qpool_colors_only_a_terminal_view():
    plain = qpool.render(REPORT)
    colored = qpool.render(REPORT, color=True)
    assert "\x1b[" not in plain and "\x1b[" in colored
    stripped = qpool._ANSI.sub("", colored)
    assert len(stripped.splitlines()) == len(plain.splitlines())
    assert "█" in stripped or "░" in stripped


def test_qpool_help_prints_a_guide_or_one_commands_options(capsys):
    # Help needs no gateway.
    assert qpool.main(["help"]) == 0
    guide = capsys.readouterr().out
    assert "qpool request 2 --reason" in guide and qpool.DEFAULT_URL in guide
    assert qpool.main(["help", "request"]) == 0
    assert "--reason REASON" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        qpool.main(["help", "nonsense"])
    with pytest.raises(SystemExit):
        qpool.main(["--help"])
    assert "qpool help" in capsys.readouterr().out


def test_holds_and_the_request_socket_appear_in_the_local_report(tmp_path, socket_dir):
    async def check():
        future = (datetime.now().astimezone() + timedelta(minutes=8)).isoformat()
        past = (datetime.now().astimezone() - timedelta(minutes=1)).isoformat()
        config = write_config(
            tmp_path,
            holds={
                "2": {"user": "bob", "reason": "eval", "until": future},
                "3": {"user": "bob", "reason": "eval", "replica": "auto-23"},
                "1": {"user": "carol", "reason": "old", "until": past},
            },
            actions={"socket": str(socket_dir / "q.sock"), "command": ["pool-gpus", "_user"]},
        )
        assert config.hold_ends()[3] is None
        host = Host()
        sampler = host.sampler()
        sampler.sample()
        engines = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
        status = HostStatus(StatusSettings("b", (("b", None),)), engines, engines, sampler)
        report = await status.local(config, Pool({"alice": Tenant()}), Scaler({"GPU-2": 1.0}))
        await engines.aclose()
        gpus = {gpu["index"]: gpu for gpu in report["gpus"]}
        assert 7 * 60 < gpus[2]["hold"]["remaining_seconds"] <= 8 * 60
        assert "claim_in_seconds" not in gpus[2]
        assert gpus[3]["hold"]["remaining_seconds"] is None
        assert "hold" not in gpus[1]  # Expired.
        assert report["actions"]["socket"].endswith("q.sock")
        assert report["actions"]["max_minutes"] == 30
        raw = json.loads((tmp_path / "gateway.json").read_text())
        # As pool-gpus writes them: numbers allowed, a holder required.
        raw["holds"]["4"] = {"user": "dave", "reason": "x", "minutes": 10, "since": future}
        (tmp_path / "gateway.json").write_text(json.dumps(raw))
        assert load_config(tmp_path / "gateway.json").holds[4]["minutes"] == 10
        raw["holds"]["4"] = {"reason": "no holder"}
        (tmp_path / "gateway.json").write_text(json.dumps(raw))
        with pytest.raises(ValueError, match="user"):
            load_config(tmp_path / "gateway.json")
        del raw["holds"]["4"]
        raw["holds"]["2"]["until"] = "soon"
        (tmp_path / "gateway.json").write_text(json.dumps(raw))
        with pytest.raises(ValueError):
            load_config(tmp_path / "gateway.json")

    run(check())


def test_render_shows_holds():
    report = json.loads(json.dumps(REPORT))
    gpu = report["hosts"][0]["gpus"][1]
    gpu.pop("claim_in_seconds")
    gpu["hold"] = {"user": "bob", "reason": "eval", "remaining_seconds": 430}
    report["hosts"][1]["gpus"][1]["hold"] = {
        "user": "bob",
        "reason": "eval",
        "remaining_seconds": None,
    }
    text = qpool.render(report, "gpu")
    assert "held for bob (7 min left): eval" in text
    assert "held for bob (starts when freed): eval" in text


def test_qpool_request_asks_this_hosts_gateway_over_its_socket(tmp_path, capsys, socket_dir):
    path = str(socket_dir / "q.sock")
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            body = json.dumps({"host": "b", "actions": {"socket": path}}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    script = tmp_path / "command.py"
    script.write_text(
        "import json, sys\n"
        "m = json.load(sys.stdin)\n"
        "ok = m['action'] != 'release'\n"
        "print(json.dumps({'ok': ok, 'lines': [sys.argv[1] + ' ' + json.dumps(m)]}))\n"
    )
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    loop = asyncio.new_event_loop()
    actions = ActionServer(ActionSettings(socket=path, command=(sys.executable, str(script))))
    loop.run_until_complete(actions.start())
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        code = qpool.main(["request", "2", "--reason", "eval", "--min", "5", "--url", url])
        assert code == 0 and seen == ["/pool/status?scope=local"]
        out = capsys.readouterr().out
        assert '"count": 2' in out and '"minutes": 5' in out and '"reason": "eval"' in out
        assert qpool.main(["release", "3", "--url", url]) == 1
        assert '"gpus": [3]' in capsys.readouterr().out
        assert qpool.main(["mine", "--json", "--url", url]) == 0
        assert json.loads(capsys.readouterr().out)["ok"] is True
    finally:
        asyncio.run_coroutine_threadsafe(actions.close(), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
        server.shutdown()
    with pytest.raises(SystemExit):
        qpool.main(["request", "2"])  # A reason is required.


def test_served_gateway_reports_status_and_takes_requests_after_reload(socket_dir):
    tmp_path = socket_dir

    async def check():
        port = free_port()
        path = str(tmp_path / "q.sock")
        script = tmp_path / "command.py"
        script.write_text("import json, sys\nprint(json.dumps({'ok': True, 'lines': ['hi']}))\n")
        add_key(tmp_path / "keys.json", "alice")
        config = {
            "port": port,
            "credentials": "keys.json",
            "models": {"logical": {"name": "model", "revision": "r", "runtime": "v"}},
            "replicas": [{"name": "e1", "url": "http://127.0.0.1:9/v1", "model": "logical"}],
            "monitor": {"interval_seconds": 0.05, "absent_seconds": 0.05},
            "status": {"name": "b", "hosts": [{"name": "b"}]},
        }
        config_path = tmp_path / "gateway.json"
        config_path.write_text(json.dumps(config))
        task = asyncio.create_task(serve(load_config(config_path), config_path, 0.05))
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
                for _ in range(200):
                    try:
                        response = await client.get("/pool/status")
                        break
                    except httpx.ConnectError:
                        await asyncio.sleep(0.05)
                report = response.json()
                assert [host["host"] for host in report["hosts"]] == ["b"]
                assert "actions" not in report["hosts"][0]
                config["actions"] = {"socket": path, "command": [sys.executable, str(script)]}
                config_path.write_text(json.dumps(config))
                for _ in range(100):
                    local = (await client.get("/pool/status", params={"scope": "local"})).json()
                    if "actions" in local:
                        break
                    await asyncio.sleep(0.05)
                await asyncio.sleep(0.2)  # The socket starts right after the reload.
                reader, writer = await asyncio.open_unix_connection(path)
                writer.write(b'{"action": "mine"}\n')
                assert json.loads(await reader.readline()) == {"ok": True, "lines": ["hi"]}
                writer.close()
                del config["status"]
                config_path.write_text(json.dumps(config))
                for _ in range(100):
                    if (await client.get("/pool/status")).status_code == 404:
                        break
                    await asyncio.sleep(0.05)
                else:
                    raise AssertionError("status stayed enabled after its removal")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    run(check())
