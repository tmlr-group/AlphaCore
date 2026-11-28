"""Check the Robotics CLI route over the installed Apollo Robotics contract."""

import signal

import pytest
from alphacore_cli.robotics import main


@pytest.fixture
def robotics_provider(monkeypatch):
    provider = pytest.importorskip(
        "alphaapollo.workflows.robotics", reason="Requires the optional Apollo provider"
    )

    class Execution:
        resume = False

    class Config:
        execution = Execution()

    monkeypatch.setattr(provider, "load_configured_robotics", lambda path, overrides: Config())
    return provider


_SIGTERM_SCRIPT = r"""
import signal
import sys
import time
from pathlib import Path

import alphaapollo.workflows.robotics as provider
from alphacore_cli.robotics import main

marker = Path(sys.argv[1])


class Execution:
    resume = False


class Config:
    execution = Execution()


def terminated_while_running(config, *, workdir, resume):
    try:
        print("running", flush=True)
        time.sleep(30)
    finally:
        # Serial episode cleanup that is still running when a second SIGTERM arrives.
        print("cleaning", flush=True)
        time.sleep(1.5)
        marker.write_text("cleaned")
    raise AssertionError("SIGTERM did not interrupt the running evaluation")


provider.load_configured_robotics = lambda path, overrides: Config()
provider.run_robotics_evaluation = terminated_while_running
previous = signal.getsignal(signal.SIGTERM)
status = main(["--config", "recipe.yaml"])
assert signal.getsignal(signal.SIGTERM) is previous
sys.exit(status)
"""


def test_sigterm_unwinds_the_running_robotics_evaluation_and_ignores_a_second_one(
    robotics_provider, tmp_path
):
    """SIGTERM runs episode cleanup; a repeated SIGTERM cannot abort that cleanup.

    The command runs in a child process, so a regression terminates only that
    child rather than this test session.
    """

    import subprocess
    import sys

    marker = tmp_path / "cleaned"
    child = subprocess.Popen(
        [sys.executable, "-c", _SIGTERM_SCRIPT, str(marker)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline() == "running\n"
        child.send_signal(signal.SIGTERM)
        assert child.stdout.readline() == "cleaning\n"
        child.send_signal(signal.SIGTERM)
        _, stderr = child.communicate(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    assert child.returncode == 128 + signal.SIGTERM, stderr
    assert "robotics terminated" in stderr
    assert marker.read_text() == "cleaned"


def test_ctrl_c_still_reports_a_cancelled_evaluation(robotics_provider, monkeypatch, capsys):
    def interrupted(config, *, workdir, resume):
        raise KeyboardInterrupt

    previous = signal.getsignal(signal.SIGTERM)
    monkeypatch.setattr(robotics_provider, "run_robotics_evaluation", interrupted)
    assert main(["--config", "recipe.yaml"]) == 130
    assert "robotics cancelled" in capsys.readouterr().err
    assert signal.getsignal(signal.SIGTERM) is previous
