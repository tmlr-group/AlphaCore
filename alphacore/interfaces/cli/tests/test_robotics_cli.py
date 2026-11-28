"""Check the Robotics CLI route over the installed Apollo Robotics contract."""

import os
import signal
import time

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


def test_sigterm_unwinds_the_running_robotics_evaluation(robotics_provider, monkeypatch, capsys):
    """SIGTERM must run episode cleanup (workspace container, worker, Pi session)."""

    cleaned = []

    def terminated_while_running(config, *, workdir, resume):
        try:
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(5)
        finally:
            cleaned.append(True)
        raise AssertionError("SIGTERM did not interrupt the running evaluation")

    previous = signal.getsignal(signal.SIGTERM)
    monkeypatch.setattr(robotics_provider, "run_robotics_evaluation", terminated_while_running)
    assert main(["--config", "recipe.yaml"]) == 128 + signal.SIGTERM
    assert cleaned == [True]
    assert "robotics terminated" in capsys.readouterr().err
    assert signal.getsignal(signal.SIGTERM) is previous


def test_ctrl_c_still_reports_a_cancelled_evaluation(robotics_provider, monkeypatch, capsys):
    def interrupted(config, *, workdir, resume):
        raise KeyboardInterrupt

    previous = signal.getsignal(signal.SIGTERM)
    monkeypatch.setattr(robotics_provider, "run_robotics_evaluation", interrupted)
    assert main(["--config", "recipe.yaml"]) == 130
    assert "robotics cancelled" in capsys.readouterr().err
    assert signal.getsignal(signal.SIGTERM) is previous
