import logging
import subprocess

import pytest
from alphacore_serving import autoscale, gpumemory, hoststatus
from alphacore_serving.gpumemory import DriverMemory, bus_id, gpu_rows, parse_memory_report

# Two GPUs as `nvidia-smi -q -d MEMORY` prints them. GPU 0 holds ~10 GiB of driver
# memory whose process has exited: the framebuffer figure misses it, BAR1 counts it.
# GPU 1 runs an engine: the framebuffer figure is the larger one.
REPORT = """
==============NVSMI LOG==============

Timestamp                                              : Thu Jan  1 00:00:00 2026
Driver Version                                         : 000.00.00

Attached GPUs                                          : 2
GPU 00000000:B1:00.0
    FB Memory Usage
        Total                                          : 40960 MiB
        Reserved                                       : 520 MiB
        Used                                           : 26 MiB
        Free                                           : 40414 MiB
    BAR1 Memory Usage
        Total                                          : 65536 MiB
        Used                                           : 10470 MiB
        Free                                           : 55066 MiB
    Conf Compute Protected Memory Usage
        Total                                          : 0 MiB
        Used                                           : 99999 MiB
        Free                                           : 0 MiB

GPU 00000000:B2:00.0
    FB Memory Usage
        Total                                          : 40960 MiB
        Reserved                                       : 520 MiB
        Used                                           : 37821 MiB
        Free                                           : 2619 MiB
    BAR1 Memory Usage
        Total                                          : 65536 MiB
        Used                                           : 900 MiB
        Free                                           : 64636 MiB
"""


# A MIG-enabled GPU: the MIG device's own memory sections are nested under the GPU and
# must not replace the GPU's figures. A stray `GPU ...` line (an error message) is
# skipped, and so is everything under it until the next GPU.
MIG_REPORT = """
Attached GPUs                                          : 2
GPU 00000000:C1:00.0
    MIG Devices
        MIG Device
            Index                                      : 0
            FB Memory Usage
                Total                                  : 9984 MiB
                Reserved                               : 0 MiB
                Used                                   : 7 MiB
                Free                                   : 9977 MiB
            BAR1 Memory Usage
                Total                                  : 16383 MiB
                Used                                   : 0 MiB
                Free                                   : 16383 MiB
    FB Memory Usage
        Total                                          : 40960 MiB
        Reserved                                       : 571 MiB
        Used                                           : 20000 MiB
        Free                                           : 20389 MiB
    BAR1 Memory Usage
        Total                                          : 65536 MiB
        Used                                           : 3 MiB
        Free                                           : 65533 MiB
GPU is lost: unable to determine the device handle for GPU 00000000:C2:00.0
    FB Memory Usage
        Used                                           : 55555 MiB
"""


def test_memory_report_takes_the_larger_of_framebuffer_and_bar1():
    assert parse_memory_report(REPORT) == {
        "00000000:B1:00.0": DriverMemory(10470, 520),
        "00000000:B2:00.0": DriverMemory(37821, 520),
    }
    assert parse_memory_report("No devices were found\n") == {}
    assert parse_memory_report(MIG_REPORT) == {"00000000:C1:00.0": DriverMemory(20000, 571)}
    with pytest.raises(ValueError):
        bus_id("is lost: unable to determine the device handle")
    assert bus_id("0000:b1:00.0") == bus_id("00000000:B1:00.0") == "00000000:B1:00.0"


def test_rows_count_driver_memory_whichever_query_figure_nvidia_smi_reports():
    driver = parse_memory_report(REPORT)

    def query(figure_0):
        return lambda argument: [
            ["00000000:b1:00.0", figure_0, "0"],
            ["00000000:B2:00.0", "37821", "1"],
            ["00000000:B3:00.0", "15", "2"],  # missing from the report: query figure only
        ]

    # A query over one GPU shows 26 MiB, one over all GPUs may show 10470 MiB:
    # the row reports 10470 MiB either way.
    for figure_0 in ("26", "10470"):
        rows = gpu_rows("index", query=query(figure_0), driver=lambda: driver)
        assert [(row["index"], row["memory_used_mib"]) for row in rows] == [
            ("0", 10470),
            ("1", 37821),
            ("2", 15),
        ]
        assert [row["memory_reserved_mib"] for row in rows] == [520, 520, 0]


def fake_nvidia_smi(monkeypatch, gpus, apps=""):
    calls = []

    def run(argv, **options):
        calls.append(argv)
        if argv[1:] == ["-q", "-d", "MEMORY"]:
            output = REPORT
        elif argv[1].startswith("--query-compute-apps"):
            output = apps
        else:
            output = gpus
        return subprocess.CompletedProcess(argv, 0, output, "")

    monkeypatch.setattr(gpumemory.subprocess, "run", run)
    return calls


def test_scaler_inventory_sees_leaked_memory_and_usable_total(monkeypatch):
    calls = fake_nvidia_smi(
        monkeypatch,
        "00000000:B1:00.0, 26, 0, GPU-a, 40960\n00000000:B2:00.0, 37821, 1, GPU-b, 40960\n",
        "GPU-b\n",
    )
    gpus = autoscale.read_gpus()
    assert gpus == [
        autoscale.Gpu(0, "GPU-a", 10470, False, 40440),
        autoscale.Gpu(1, "GPU-b", 37821, True, 40440),
    ]
    assert gpus[0].memory_free_mib == 29970
    assert len(calls) == 3  # one call each for apps, GPUs and the memory report


def test_status_sample_reports_leaked_memory_as_used(monkeypatch):
    fake_nvidia_smi(
        monkeypatch,
        "00000000:B1:00.0, 26, 0, GPU-a, 0, 40960\n00000000:B2:00.0, 37821, 1, GPU-b, 97, 40960\n",
        "GPU-b, 42, 37796\n",
    )
    gpus, processes = hoststatus.read_gpu_sample()
    assert gpus == [
        {
            "index": 0,
            "uuid": "GPU-a",
            "util": 0,
            "memory_used_mib": 10470,
            "memory_total_mib": 40960,
        },
        {
            "index": 1,
            "uuid": "GPU-b",
            "util": 97,
            "memory_used_mib": 37821,
            "memory_total_mib": 40960,
        },
    ]
    assert processes == [{"gpu_uuid": "GPU-b", "pid": 42, "memory_mib": 37796}]


def test_status_falls_back_to_the_query_figure_when_the_memory_report_fails(monkeypatch, caplog):
    gpus = "00000000:B1:00.0, 26, 0, GPU-a, 0, 40960\n"

    def run(argv, **options):
        if argv[1:] == ["-q", "-d", "MEMORY"]:
            raise subprocess.CalledProcessError(15, argv)
        output = gpus if argv[1].startswith("--query-gpu") else ""
        return subprocess.CompletedProcess(argv, 0, output, "")

    monkeypatch.setattr(gpumemory.subprocess, "run", run)
    monkeypatch.setattr(hoststatus, "_driver_warned_at", float("-inf"))
    with caplog.at_level(logging.WARNING, logger="alphacore_serving.hoststatus"):
        for _ in range(3):
            sampled, _ = hoststatus.read_gpu_sample()
            assert sampled[0]["memory_used_mib"] == 26
    assert len([r for r in caplog.records if "memory report failed" in r.message]) == 1
    # The scaler fails closed: no inventory, so nothing looks idle this scan.
    with pytest.raises(subprocess.CalledProcessError):
        autoscale.read_gpus()


def test_status_warning_about_the_memory_report_is_rate_limited(monkeypatch, caplog):
    def failing():
        raise subprocess.TimeoutExpired(["nvidia-smi"], 30)

    clock = {"now": 0.0}
    monkeypatch.setattr(hoststatus, "_driver_warned_at", float("-inf"))
    with caplog.at_level(logging.WARNING, logger="alphacore_serving.hoststatus"):
        for now in (0.0, 100.0, hoststatus.DRIVER_WARNING_SECONDS + 1):
            clock["now"] = now
            assert hoststatus.driver_memory_or_empty(failing, lambda: clock["now"]) == {}
    assert len([r for r in caplog.records if "memory report failed" in r.message]) == 2
    assert hoststatus.driver_memory_or_empty(lambda: {"x": 1}) == {"x": 1}
