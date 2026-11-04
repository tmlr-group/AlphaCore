"""Real ordinary scene transitions and fail-before-effect protocol checks."""

import importlib.util

import pytest

from alphacore.environments.robotics.mujoco import MujocoEpisode, MujocoScene
from alphacore.environments.robotics.protocol import RobotProtocolError, is_robot_episode
from alphacore.environments.robotics.schemas import RobotAction

XML = """<mujoco model="core_explicit_slider">
  <option timestep="0.005" gravity="0 0 0" integrator="RK4"/>
  <worldbody><body name="slider">
    <joint name="slide" type="slide" axis="1 0 0" range="-0.5 0.5" damping="20"/>
    <geom type="box" size="0.05 0.05 0.05" mass="1"/>
  </body></worldbody>
  <actuator><position name="position" joint="slide" kp="100"
    ctrllimited="true" ctrlrange="-0.5 0.5"/></actuator>
</mujoco>"""


@pytest.fixture
def episode():
    pytest.importorskip("mujoco")
    selected = MujocoEpisode(MujocoScene(XML, "slider", (0.0,)))
    try:
        yield selected
    finally:
        selected.close()


def test_scene_configuration_is_explicit_without_importing_simulator():
    scene = MujocoScene(XML, "slider", (0,))
    assert scene.initial_qpos == (0.0,)
    assert len(scene.sha256) == 64
    assert scene.sha256 != MujocoScene(XML + "\n", "slider", (0,)).sha256
    assert is_robot_episode(MujocoEpisode(scene))


@pytest.mark.parametrize(
    "change",
    [
        {"xml": '<mujoco><include file="untracked.xml"/></mujoco>'},
        {"xml": '<mujoco><asset><mesh file="untracked.stl"/></asset></mujoco>'},
        {"xml": "<mujoco><extension/></mujoco>"},
        {"initial_qpos": (True,)},
        {"initial_qpos": (float("nan"),)},
        {"steps_per_action": True},
        {"max_simulator_steps": 0},
        {"steps_per_action": 401},
    ],
)
def test_scene_refuses_unbound_or_invalid_inputs(change):
    kwargs = {"xml": XML, "end_effector_body": "slider", "initial_qpos": (0.0,)}
    kwargs.update(change)
    with pytest.raises(ValueError):
        MujocoScene(**kwargs)


def test_real_scene_changes_position_with_exact_step_counts(episode):
    initial = episode.reset()
    assert initial.observation.proprioception.end_effector_position_m == (0.0, 0.0, 0.0)
    assert initial.status.episode_steps_used == 0
    assert initial.status.success is None
    positions = []
    for count in range(1, 5):
        result = episode.execute(RobotAction("mujoco_control", {"controls": [0.25]}))
        positions.append(result.observation.proprioception.end_effector_position_m[0])
        assert result.simulator_steps_executed == 100
        assert result.status.episode_steps_used == count * 100
        assert result.status.success is None
    assert 0 < positions[0] < positions[-1]
    assert positions[-1] == pytest.approx(0.25, abs=0.001)
    assert result.status.truncated and not result.status.terminated
    assert result.status.termination_reason == "max_steps"
    with pytest.raises(RobotProtocolError):
        episode.execute(RobotAction("mujoco_control", {"controls": [0.25]}))
    with pytest.raises(RobotProtocolError):
        episode.reset()


@pytest.mark.parametrize(
    "action",
    [
        RobotAction("unavailable", {"controls": [0]}),
        RobotAction("mujoco_control", {"controls": []}),
        RobotAction("mujoco_control", {"controls": [True]}),
        RobotAction("mujoco_control", {"controls": [1]}),
        RobotAction("mujoco_control", {"controls": [0], "steps": 100000}),
        RobotAction("mujoco_control", {"controls": "0"}),
    ],
)
def test_invalid_controls_have_no_simulator_effect(episode, action):
    before = episode.reset()
    with pytest.raises(ValueError):
        episode.execute(action)
    assert episode.status() == before.status
    assert episode.observe() == before.observation


def test_final_action_cannot_exceed_remaining_native_steps():
    pytest.importorskip("mujoco")
    episode = MujocoEpisode(MujocoScene(XML, "slider", (0,), 100, 150))
    try:
        episode.reset()
        episode.execute(RobotAction("mujoco_control", {"controls": [0.25]}))
        result = episode.execute(RobotAction("mujoco_control", {"controls": [0.25]}))
        assert result.simulator_steps_executed == 50
        assert result.status.episode_steps_used == 150
    finally:
        episode.close()


def test_partial_reset_failure_and_repeated_close_release_owned_state():
    pytest.importorskip("mujoco")
    episode = MujocoEpisode(MujocoScene(XML, "missing-body", (0,)))
    with pytest.raises(ValueError, match="body"):
        episode.reset()
    episode.close()
    episode.close()
    with pytest.raises(RobotProtocolError):
        episode.observe()
    with pytest.raises(RobotProtocolError):
        episode.reset()


def test_simulator_failure_does_not_allow_another_action(episode, monkeypatch):
    mujoco = pytest.importorskip("mujoco")
    episode.reset()

    def broken_step(*args):
        raise RuntimeError("native failure")

    monkeypatch.setattr(mujoco, "mj_step", broken_step)
    with pytest.raises(RuntimeError, match="native failure"):
        episode.execute(RobotAction("mujoco_control", {"controls": [0.25]}))
    assert episode.status().termination_reason == "simulator_failure"
    assert episode.status().episode_steps_used == 0
    with pytest.raises(RobotProtocolError):
        episode.execute(RobotAction("mujoco_control", {"controls": [0.25]}))


def test_native_warning_cannot_hide_an_automatically_reset_state(episode, monkeypatch):
    mujoco = pytest.importorskip("mujoco")
    episode.reset()
    original = mujoco.mj_step

    def warn(model, data):
        original(model, data)
        data.warning[mujoco.mjtWarning.mjWARN_BADQPOS].number += 1

    monkeypatch.setattr(mujoco, "mj_step", warn)
    with pytest.raises(RobotProtocolError, match="warning"):
        episode.execute(RobotAction("mujoco_control", {"controls": [0.25]}))
    assert episode.status().episode_steps_used == 1
    assert episode.status().termination_reason == "simulator_failure"


def test_selected_real_profile_has_no_business_packages():
    # This assertion runs only in the separately prepared Core/MuJoCo profile.
    # General repository test profiles may deliberately contain optional clients.
    import os

    if os.environ.get("ALPHACORE_TEST_MUJOCO_STANDALONE") != "1":
        pytest.skip("requires the explicit Core/MuJoCo-only acceptance environment")
    pytest.importorskip("mujoco")
    for name in ("alphaapollo", "alphadiana", "alphahebe"):
        assert importlib.util.find_spec(name) is None
