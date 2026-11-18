import asyncio
import sys

import pytest
from alphacore_serving.autoscale import Gpu, IdleGpuScaler, ScalerSettings, pick_groups

URLS = {"auto-a": "http://127.0.0.1:19403/v1", "auto-b": "http://127.0.0.1:19404/v1"}


class Host:
    """Scripted GPU inventory, clock and listening ports."""

    def __init__(self, count):
        self.now = 0.0
        self.busy = set()
        self.memory = dict.fromkeys(range(count), 0)
        self.open_ports = set()

    def read(self):
        return [
            Gpu(index, f"GPU-{index}", memory, index in self.busy)
            for index, memory in self.memory.items()
        ]

    def scaler(self, **options):
        settings = ScalerSettings(
            slots=("auto-a", "auto-b"),
            launch=("start", "{name}", "{port}", "{gpus}", "{gpu_uuids}"),
            idle_seconds=100,
            startup_grace_seconds=50,
            **options,
        )
        return IdleGpuScaler(
            settings,
            URLS,
            read=self.read,
            port_open=lambda port: port in self.open_ports,
            clock=lambda: self.now,
        )


def test_only_groups_idle_for_the_whole_window_are_planned():
    host = Host(4)
    scaler = host.scaler(gpus_per_replica=2, gpu_domains=((0, 1), (2, 3)))
    host.busy = {1}
    assert scaler.plan() == []
    host.now = 60
    host.busy = set()  # GPU 1 starts its idle window only now
    assert scaler.plan() == []
    host.now = 100
    planned = scaler.plan()
    assert [(slot, [gpu.index for gpu in group]) for slot, group in planned] == [("auto-a", [2, 3])]
    assert scaler.argv(*planned[0]) == ["start", "auto-a", "19403", "2,3", "GPU-2,GPU-3"]
    host.memory[0] = 2048  # another user's allocation without a visible process
    host.now = 160
    assert [slot for slot, _ in scaler.plan()] == ["auto-a"]
    assert [gpu.index for gpu in scaler.plan()[0][1]] == [2, 3]


def test_launch_resets_idle_window_and_respects_startup_grace(tmp_path):
    async def check():
        host = Host(2)
        marker = tmp_path / "launched"
        settings = ScalerSettings(
            slots=("auto-a", "auto-b"),
            launch=(
                sys.executable,
                "-c",
                f"open({str(marker)!r}, 'a').write('{{name}} {{gpus}}\\n')",
            ),
            idle_seconds=100,
            startup_grace_seconds=50,
        )
        scaler = IdleGpuScaler(
            settings,
            URLS,
            read=host.read,
            port_open=lambda port: port in host.open_ports,
            clock=lambda: host.now,
        )
        scaler.plan()
        host.now = 100
        planned = scaler.plan()
        assert [(slot, group[0].index) for slot, group in planned] == [("auto-a", 0), ("auto-b", 1)]
        for slot, group in planned:
            await scaler.launch(slot, group)
        assert marker.read_text().splitlines() == ["auto-a 0", "auto-b 1"]
        # The engines are still loading: nothing new is planned during the grace period.
        host.now = 120
        assert scaler.plan() == []
        # auto-a came up; auto-b crashed and its GPU went idle again, so it needs a new
        # full idle window before the slot is retried. Nothing is ever stopped.
        host.open_ports = {19403}
        host.busy = {0}
        host.now = 219
        assert scaler.plan() == []
        host.now = 221
        assert [(slot, group[0].index) for slot, group in scaler.plan()] == [("auto-b", 1)]

    asyncio.run(check())


def test_excluded_gpus_are_never_claimed():
    host = Host(4)
    scaler = host.scaler(exclude_gpus=(1, 3))
    scaler.plan()
    host.now = 100
    assert [(slot, group[0].index) for slot, group in scaler.plan()] == [
        ("auto-a", 0),
        ("auto-b", 2),
    ]
    paired = Host(4).scaler(gpus_per_replica=2, exclude_gpus=(1,))
    paired.plan()
    paired._clock = lambda: 100
    assert [[gpu.index for gpu in group] for _, group in paired.plan()] == [[0, 2]]


def test_groups_form_inside_domains_first_then_from_any_leftover_gpus():
    switches = ((0, 1, 2, 3), (4, 5, 6, 7))
    assert pick_groups({2, 4, 6}, 2, switches) == [[4, 6]]
    assert pick_groups({1, 2, 3, 5}, 2, switches) == [[1, 2], [3, 5]]
    assert pick_groups({0, 3, 4, 7}, 2, switches) == [[0, 3], [4, 7]]
    assert pick_groups({2, 4, 6}, 2) == [[2, 4]]
    assert pick_groups({1, 4}, 1, switches) == [[1], [4]]
    assert pick_groups({5}, 2, switches) == []
    host = Host(8)
    scaler = host.scaler(gpus_per_replica=2, gpu_domains=switches)
    host.busy = {0, 1, 3, 5, 7}
    scaler.plan()
    host.now = 100
    assert [[gpu.index for gpu in group] for _, group in scaler.plan()] == [[4, 6]]


def test_settings_and_slots_are_validated():
    with pytest.raises(ValueError):
        ScalerSettings(slots=(), launch=("x",))
    with pytest.raises(ValueError, match="not configured"):
        IdleGpuScaler(ScalerSettings(slots=("missing",), launch=("x",)), URLS)


def test_update_keeps_idle_timers_and_applies_new_exclusions():
    host = Host(2)
    scaler = host.scaler()
    scaler.plan()
    host.now = 100
    assert [group[0].index for _, group in scaler.plan()] == [0, 1]
    scaler.update(
        ScalerSettings(
            slots=("auto-a", "auto-b"),
            launch=("start",),
            idle_seconds=100,
            startup_grace_seconds=50,
            exclude_gpus=(0,),
        ),
        URLS,
    )
    assert [group[0].index for _, group in scaler.plan()] == [1]  # GPU 1 kept its idle time
    with pytest.raises(ValueError, match="not configured"):
        scaler.update(ScalerSettings(slots=("missing",), launch=("x",)), URLS)


def test_held_gpus_are_busy_until_the_hold_ends_then_wait_a_full_idle_window():
    host = Host(2)
    scaler = host.scaler()
    wall = {"now": 1000.0}
    scaler._wall = lambda: wall["now"]
    scaler.holds = {0: None, 1: 1050.0}  # GPU 0 waits for its end time; GPU 1 ends at 1050.
    scaler.plan()
    host.now, wall["now"] = 100, 1100.0
    assert scaler.plan() == []  # GPU 1's hold has ended, but its idle window starts now.
    assert scaler.idle_for("GPU-0") is None and scaler.idle_for("GPU-1") == 0
    host.now = 200
    assert [group[0].index for _, group in scaler.plan()] == [1]
    assert scaler.held() == {0}
