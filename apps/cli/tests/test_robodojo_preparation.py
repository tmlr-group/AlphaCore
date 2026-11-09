"""Forward explicit budgets without changing calls to older Diana providers."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from alphacore_cli.evaluation import data_robotics_prepare_robodojo as command


@pytest.fixture
def calls(monkeypatch):
    observed = []

    def prepare(**kwargs):
        observed.append(kwargs)
        return SimpleNamespace(root=Path("prepared"))

    monkeypatch.setattr(
        command, "preparation_provider", lambda name: (None, SimpleNamespace(prepare=prepare))
    )
    return observed


def test_omitting_extension_preserves_legacy_provider_arguments(calls):
    command.main(["--native-checkout", "native"])
    assert len(calls) == 1
    assert "extra_episode_steps" not in calls[0]
    assert calls[0]["native_checkout"] == "native"
    assert calls[0]["eval_seed"] == 0 and calls[0]["memory"] is False


@pytest.mark.parametrize("steps", [0, 1000])
def test_explicit_extension_reaches_the_preparation_provider(calls, steps):
    command.main(["--native-checkout", "native", "--extra-episode-steps", str(steps)])
    assert calls[0]["extra_episode_steps"] == steps


@pytest.mark.parametrize("value", ["-1", "1.5", "True"])
def test_invalid_extension_cannot_reach_preparation(calls, value):
    with pytest.raises(SystemExit) as error:
        command.main(["--native-checkout", "native", "--extra-episode-steps", value])
    assert error.value.code == 2 and calls == []
