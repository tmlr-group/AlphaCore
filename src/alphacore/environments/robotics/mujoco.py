"""Explicit, headless MuJoCo episodes without benchmark or agent dependencies."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import ClassVar, Literal
from xml.etree import ElementTree

from alphacore.environments.robotics.protocol import ROBOT_EPISODE_CAPABILITY, RobotProtocolError
from alphacore.environments.robotics.schemas import (
    PublicRobotObservation,
    PublicRobotProprioception,
    PublicRobotResetResult,
    PublicRobotTransition,
    RobotAction,
    RobotActionCapabilities,
    RobotEpisodeStatus,
)


@dataclass(frozen=True, slots=True)
class MujocoScene:
    """A self-contained MJCF scene and caller-selected execution bounds.

    The selected body represents the end effector and is observed in world
    metres. No joint coordinates are relabelled as angles or distances. External
    assets/includes/plugins are unsupported in this initial explicit scene port;
    the XML content hash therefore identifies the complete scene input.
    """

    xml: str
    end_effector_body: str
    initial_qpos: tuple[float, ...]
    steps_per_action: int = 100
    max_simulator_steps: int = 400

    def __post_init__(self) -> None:
        if not isinstance(self.xml, str) or not self.xml.strip():
            raise ValueError("xml must contain a self-contained MJCF scene")
        root = ElementTree.fromstring(self.xml)
        if root.tag != "mujoco":
            raise ValueError("xml must have a mujoco root")
        for node in root.iter():
            if node.tag in {"include", "plugin", "extension"} or "file" in node.attrib:
                raise ValueError("external scene assets, includes and plugins are unsupported")
        if not isinstance(self.end_effector_body, str) or not self.end_effector_body.strip():
            raise ValueError("end_effector_body must be a non-empty body name")
        if not isinstance(self.initial_qpos, tuple) or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
            for v in self.initial_qpos
        ):
            raise ValueError("initial_qpos must be a tuple of finite numbers")
        object.__setattr__(self, "initial_qpos", tuple(map(float, self.initial_qpos)))
        for name in ("steps_per_action", "max_simulator_steps"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.steps_per_action > self.max_simulator_steps:
            raise ValueError("steps_per_action exceeds max_simulator_steps")

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.xml.encode("utf-8")).hexdigest()


class MujocoEpisode:
    """One reset, finite controls, exact native-step accounting and owned cleanup.

    ``RobotAction('mujoco_control', {'controls': [...]})`` supplies MuJoCo ctrl
    values in XML actuator order. The scene defines their physical meaning and
    range; undeclared/unbounded controls are refused at reset. Task completion
    and success predicates belong to the caller. The only automatic terminal
    condition here is truncation at the caller-supplied simulator-step limit.
    """

    _alphaapollo_robot_episode_capability: ClassVar[Literal["alphaapollo.robot_episode.v1"]] = (
        ROBOT_EPISODE_CAPABILITY
    )

    def __init__(self, scene: MujocoScene) -> None:
        if not isinstance(scene, MujocoScene):
            raise TypeError("scene must be MujocoScene")
        self.scene = scene
        self._reset_attempted = False
        self._closed = False
        self._model = self._data = self._mujoco = None
        self._body_id = None
        self._steps = 0
        self._failed = False

    def reset(self) -> PublicRobotResetResult:
        if self._closed or self._reset_attempted:
            raise RobotProtocolError("a MuJoCo episode can be reset exactly once")
        self._reset_attempted = True
        try:
            import mujoco

            model = mujoco.MjModel.from_xml_string(self.scene.xml)
            if model.nq != len(self.scene.initial_qpos):
                raise ValueError("initial_qpos length does not match the compiled scene")
            if model.nu < 1 or not all(model.actuator_ctrllimited):
                raise ValueError("every actuator must declare a finite control range")
            for lower, upper in model.actuator_ctrlrange:
                if not (math.isfinite(lower) and math.isfinite(upper) and lower < upper):
                    raise ValueError("every actuator must declare a finite control range")
            body_id = mujoco.mj_name2id(
                model, mujoco.mjtObj.mjOBJ_BODY, self.scene.end_effector_body
            )
            if body_id < 1:
                raise ValueError("end_effector_body must name a non-world scene body")
            data = mujoco.MjData(model)
            data.qpos[:] = self.scene.initial_qpos
            mujoco.mj_forward(model, data)
            self._mujoco, self._model, self._data, self._body_id = mujoco, model, data, body_id
            self._check_native_state()
            return PublicRobotResetResult(self.observe(), self.status())
        except BaseException:
            self.close()
            raise

    def _require_initialized(self) -> None:
        if self._closed or self._data is None:
            raise RobotProtocolError("the MuJoCo episode is not active")

    def _check_native_state(self) -> None:
        # MuJoCo may reset unstable state to finite values after a warning.
        # A finite observation alone must not silently certify that trajectory.
        if any(int(warning.number) for warning in self._data.warning):
            raise RobotProtocolError("MuJoCo reported a native simulation warning")
        if not all(math.isfinite(float(v)) for v in (*self._data.qpos, *self._data.qvel)):
            raise RobotProtocolError("MuJoCo produced a nonfinite state")

    def observe(self) -> PublicRobotObservation:
        self._require_initialized()
        position = tuple(float(v) for v in self._data.xpos[self._body_id])
        return PublicRobotObservation(
            proprioception=PublicRobotProprioception(end_effector_position_m=position),
            observation_timestamp=format(float(self._data.time), ".17g"),
        )

    def status(self) -> RobotEpisodeStatus:
        self._require_initialized()
        limit = self._steps >= self.scene.max_simulator_steps
        return RobotEpisodeStatus(
            terminated=self._failed,
            truncated=limit and not self._failed,
            success=None,
            termination_reason="simulator_failure"
            if self._failed
            else "max_steps"
            if limit
            else None,
            episode_steps_used=self._steps,
        )

    def action_capabilities(self) -> RobotActionCapabilities:
        return RobotActionCapabilities(semantic_actions=frozenset({"mujoco_control"}))

    def execute(self, action: RobotAction) -> PublicRobotTransition:
        self._require_initialized()
        if self.status().done:
            raise RobotProtocolError("cannot execute after the episode is terminal")
        if not isinstance(action, RobotAction) or action.kind != "mujoco_control":
            raise ValueError("expected a mujoco_control RobotAction")
        if set(action.arguments) != {"controls"}:
            raise ValueError("mujoco_control accepts only controls")
        controls = action.arguments["controls"]
        if not isinstance(controls, tuple) or len(controls) != self._model.nu:
            raise ValueError("controls must match the compiled actuator count")
        for value, (lower, upper) in zip(controls, self._model.actuator_ctrlrange):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not lower <= value <= upper
            ):
                raise ValueError("controls must be finite and inside their declared ranges")
        count = min(self.scene.steps_per_action, self.scene.max_simulator_steps - self._steps)
        self._data.ctrl[:] = controls
        try:
            for _ in range(count):
                self._mujoco.mj_step(self._model, self._data)
                self._steps += 1
                self._check_native_state()
            # mj_step's derived body transforms precede its final integration;
            # publish the actual resulting state, not the previous step's pose.
            self._mujoco.mj_forward(self._model, self._data)
            self._check_native_state()
            observation = self.observe()
        except BaseException:
            self._failed = True
            raise
        return PublicRobotTransition(observation, count, self.status())

    def close(self) -> None:
        self._closed = True
        self._data = self._model = self._mujoco = self._body_id = None


__all__ = ["MujocoEpisode", "MujocoScene"]
