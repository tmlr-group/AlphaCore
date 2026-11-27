import json
import os

from alphacore_serving import qpool
from alphacore_serving.usage import BUCKET_SECONDS, WINDOW_SECONDS, Usage


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def test_counts_requests_and_failures_within_the_last_day():
    clock = Clock()
    usage = Usage(clock=clock)
    usage.record("alice", failed=False)
    usage.record("alice", failed=True)
    usage.record("bob", failed=False)
    assert usage.totals() == {
        "alice": {"requests": 2, "failed": 1},
        "bob": {"requests": 1, "failed": 0},
    }
    clock.now += WINDOW_SECONDS + 2 * BUCKET_SECONDS
    usage.record("bob", failed=True)
    assert usage.totals() == {"bob": {"requests": 1, "failed": 1}}


def test_totals_add_up_every_gateway_process_and_drop_old_files(tmp_path):
    clock = Clock()
    old, new = Usage(str(tmp_path), clock=clock), Usage(str(tmp_path), clock=clock)
    old.record("alice", failed=True)
    old.save()
    new.record("alice", failed=False)
    assert new.totals() == {"alice": {"requests": 2, "failed": 1}}
    new.save()
    files = sorted(tmp_path.glob("usage-*.json"))
    assert len(files) == 2 and all(json.loads(path.read_text()) for path in files)
    (tmp_path / "usage-broken.json").write_text("{")  # A torn file is skipped.
    assert new.totals()["alice"]["requests"] == 2
    clock.now += WINDOW_SECONDS + 2 * BUCKET_SECONDS
    for path in files:
        os.utime(path, (clock.now - WINDOW_SECONDS * 2,) * 2)
    assert new.totals() == {}
    assert not (
        set(tmp_path.glob("usage-*.json"))
        - {tmp_path / "usage-broken.json"}
        - {tmp_path / new._name}
    )


def test_qpool_shows_last_day_usage_per_user():
    host = {
        "host": "node-a",
        "replicas": [],
        "gpus": [],
        "tenants": {"alice": {"active": 2, "queued": 0}},
        "usage": {"alice": {"requests": 40, "failed": 3}, "bob": {"requests": 7, "failed": 0}},
    }
    report = {"via": "node-a", "time": "t", "hosts": [host, host | {"host": "node-b"}]}
    text = qpool.render(report, "pool")
    assert "24H REQUESTS" in text and "Last 24 h: 94 requests, 6 failed (6.4%)" in text
    alice = next(line for line in text.splitlines() if line.startswith("alice"))
    assert alice.split() == ["alice", "4", "0", "80", "6"]
    without = {"via": "x", "time": "t", "hosts": [{k: v for k, v in host.items() if k != "usage"}]}
    assert "24H" not in qpool.render(without, "pool")
