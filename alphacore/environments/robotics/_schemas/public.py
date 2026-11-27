# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Provider-neutral public robotics DTOs and episode lifecycle snapshots."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Literal

from alphacore.artifacts.schemas import ArtifactRef
from alphacore.environments.robotics._schemas.validation import (
    _copy_artifact_ref,
    _finite_vector,
    _non_empty,
    _non_negative_int,
    _require_sequence,
)


class RobotCameraRole(str, Enum):
    """Stable public camera roles independent of Backend metadata keys."""

    FIXED = "fixed_camera"
    WRIST = "wrist_camera"
    AUXILIARY = "auxiliary_camera"
    LEFT_WRIST = "left_wrist_camera"
    RIGHT_WRIST = "right_wrist_camera"


class RobotImageOrientation(str, Enum):
    """Stored RGB orientation needed by downstream model adapters."""

    RAW = "raw"
    UPRIGHT = "upright"
    ROTATE_180 = "rotate_180"


@dataclass(frozen=True, slots=True)
class PublicRobotRGBView:
    """One public RGB view whose artifact handle is resolved before model use."""

    name: str
    role: RobotCameraRole
    artifact_ref: ArtifactRef
    orientation: RobotImageOrientation | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _non_empty(self.name, path="$.name"))
        try:
            role = RobotCameraRole(self.role)
        except ValueError as exc:
            raise ValueError(f"$.role is unsupported: {self.role!r}") from exc
        object.__setattr__(self, "role", role)
        orientation = self.orientation
        if orientation is not None:
            try:
                orientation = RobotImageOrientation(orientation)
            except ValueError as exc:
                raise ValueError(f"$.orientation is unsupported: {self.orientation!r}") from exc
        object.__setattr__(self, "orientation", orientation)
        ref = _copy_artifact_ref(self.artifact_ref, path="$.artifact_ref")
        if not (ref.type or "").startswith("image/"):
            raise ValueError("$.artifact_ref must identify an image artifact")
        object.__setattr__(self, "artifact_ref", ref)


_PROPRIO_SHAPES: tuple[tuple[str, int | None], ...] = (
    ("joint_positions_rad", None),
    ("gripper_joint_positions_m", None),
    ("end_effector_position_m", 3),
    ("end_effector_quaternion_xyzw", 4),
    ("base_position_m", 3),
    ("base_quaternion_xyzw", 4),
    ("torso_joint_positions_m", 1),
    ("torso_joint_limits_m", 2),
    ("end_effector_position_in_base_m", 3),
    ("end_effector_quaternion_in_base_xyzw", 4),
)


@dataclass(frozen=True, slots=True)
class PublicRobotProprioception:
    """Selected robot state with fixed units and coordinate frame.

    Joint positions are radians, gripper joint positions are metres, the
    end-effector position is metres in the Backend world frame, and its
    quaternion uses XYZW component order in that same frame. Mobile bases
    additionally publish the base site pose in the world frame and the
    end-effector pose expressed in that base frame (the quantities the
    RoboCasa reference evaluation consumes), all XYZW/metre, straight from
    the Backend's own sensors.
    """

    joint_positions_rad: tuple[float, ...] | Sequence[float] | None = None
    # Gripper DOF count is embodiment-specific (the pinned LIBERO and RoboCasa
    # arms both have two fingers, but the DTO is robot-generic), so the width
    # stays open here; consumers that need a fixed width validate it.
    gripper_joint_positions_m: tuple[float, ...] | Sequence[float] | None = None
    end_effector_position_m: tuple[float, float, float] | Sequence[float] | None = None
    end_effector_quaternion_xyzw: tuple[float, float, float, float] | Sequence[float] | None = None
    base_position_m: tuple[float, float, float] | Sequence[float] | None = None
    base_quaternion_xyzw: tuple[float, float, float, float] | Sequence[float] | None = None
    torso_joint_positions_m: tuple[float] | Sequence[float] | None = None
    torso_joint_limits_m: tuple[float, float] | Sequence[float] | None = None
    end_effector_position_in_base_m: tuple[float, float, float] | Sequence[float] | None = None
    end_effector_quaternion_in_base_xyzw: (
        tuple[float, float, float, float] | Sequence[float] | None
    ) = None
    end_effector_frame: Literal["world"] = "world"
    # A backend's discrete closed-state sensor is distinct from measured
    # finger displacement. None means that this signal is not published.
    gripper_closed: bool | None = None

    def __post_init__(self) -> None:
        if self.end_effector_frame != "world":
            raise ValueError("$.end_effector_frame must be 'world'")
        if self.gripper_closed is not None and type(self.gripper_closed) is not bool:
            raise ValueError("$.gripper_closed must be a boolean or None")
        populated = self.gripper_closed is not None
        for name, length in _PROPRIO_SHAPES:
            value = getattr(self, name)
            if value is None:
                continue
            populated = True
            object.__setattr__(
                self,
                name,
                _finite_vector(value, path=f"$.{name}", length=length),
            )
        if not populated:
            raise ValueError("public proprioception must contain at least one selected signal")


@dataclass(frozen=True, slots=True)
class PublicRobotArmState:
    """One measured arm in its declared frame; opening is normalized, not metres."""

    joint_positions_rad: tuple[float, ...]
    end_effector_position_m: tuple[float, float, float]
    end_effector_quaternion_xyzw: tuple[float, float, float, float]
    gripper_opening: float
    end_effector_frame: str = "world"

    def __post_init__(self) -> None:
        if self.end_effector_frame not in {"world", "environment_origin"}:
            raise ValueError("unsupported end_effector_frame")
        for name, length in (
            ("joint_positions_rad", None),
            ("end_effector_position_m", 3),
            ("end_effector_quaternion_xyzw", 4),
        ):
            object.__setattr__(
                self, name, _finite_vector(getattr(self, name), path=name, length=length)
            )
        if not math.isclose(
            sum(v * v for v in self.end_effector_quaternion_xyzw), 1.0, abs_tol=1e-5
        ):
            raise ValueError("arm quaternion must have unit norm")
        if (
            isinstance(self.gripper_opening, bool)
            or not isinstance(self.gripper_opening, (int, float))
            or not 0 <= self.gripper_opening <= 1
        ):
            raise ValueError("gripper_opening must be finite in [0, 1], 0 closed / 1 open")


@dataclass(frozen=True, slots=True)
class PublicRobotObservation:
    """Provider-neutral observation safe for public robotics consumers.

    The DTO deliberately has no generic ``to_dict`` method. Image artifact
    references are resolver handles, not model-visible data, and consumers
    must choose an explicit projection for the Agent or provider transport.
    """

    rgb_views: tuple[PublicRobotRGBView, ...] | Sequence[PublicRobotRGBView] = ()
    proprioception: PublicRobotProprioception | None = None
    observation_timestamp: str = ""
    arms: Mapping[str, PublicRobotArmState] = field(default_factory=dict)

    def __post_init__(self) -> None:
        views = tuple(_require_sequence(self.rgb_views, message="$.rgb_views must be a sequence"))
        if any(not isinstance(view, PublicRobotRGBView) for view in views):
            raise TypeError("$.rgb_views must contain only PublicRobotRGBView values")
        names = [view.name for view in views]
        if len(names) != len(set(names)):
            raise ValueError("$.rgb_views names must be unique")
        if self.proprioception is not None and not isinstance(
            self.proprioception, PublicRobotProprioception
        ):
            raise TypeError("$.proprioception must be PublicRobotProprioception or None")
        if not isinstance(self.observation_timestamp, str):
            raise TypeError("$.observation_timestamp must be a string")
        object.__setattr__(self, "rgb_views", views)
        if not isinstance(self.arms, Mapping):
            raise TypeError("arms must map arm names to PublicRobotArmState")
        for name, state in self.arms.items():
            _non_empty(name, path="arms.name")
            if not isinstance(state, PublicRobotArmState):
                raise TypeError("arms values must be PublicRobotArmState")
        if self.arms and self.proprioception is not None:
            raise ValueError(
                "named arms and legacy single-arm proprioception are mutually exclusive"
            )
        object.__setattr__(self, "arms", MappingProxyType(dict(self.arms)))


@dataclass(frozen=True, slots=True)
class RobotEpisodeStatus:
    """Atomic public snapshot of one robot episode's lifecycle state.

    ``episode_steps_used`` counts native simulator steps since reset.  Reset
    settling is environment initialization, not policy work: backends that
    settle (LIBERO's official dummy-action stabilization) report the audit
    count in ``reset_settle_steps`` without folding it into the action
    budget; a remote worker may publish its synchronized audit count.
    """

    terminated: bool
    truncated: bool
    success: bool | None
    termination_reason: str | None
    episode_steps_used: int
    reset_settle_steps: int = 0

    def __post_init__(self) -> None:
        for name in ("terminated", "truncated"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"$.{name} must be a bool")
        if self.success is not None and not isinstance(self.success, bool):
            raise TypeError("$.success must be a bool or None")
        if self.success is not None and not self.done:
            raise ValueError("$.success requires a terminal episode")
        if self.done and self.termination_reason is None:
            raise ValueError("a terminal episode requires $.termination_reason")
        if not self.done and self.termination_reason is not None:
            raise ValueError("a running episode cannot have $.termination_reason")
        if self.termination_reason is not None:
            object.__setattr__(
                self,
                "termination_reason",
                _non_empty(self.termination_reason, path="$.termination_reason"),
            )
        for name in ("episode_steps_used", "reset_settle_steps"):
            _non_negative_int(getattr(self, name), path=f"$.{name}")

    @property
    def done(self) -> bool:
        """Return whether the episode ended for any reason."""

        return self.terminated or self.truncated


@dataclass(frozen=True, slots=True)
class PublicRobotResetResult:
    """Public reset result without private backend provenance."""

    observation: PublicRobotObservation
    status: RobotEpisodeStatus

    def __post_init__(self) -> None:
        if not isinstance(self.observation, PublicRobotObservation):
            raise TypeError("observation must be a PublicRobotObservation")
        if not isinstance(self.status, RobotEpisodeStatus):
            raise TypeError("status must be a RobotEpisodeStatus")


@dataclass(frozen=True, slots=True)
class PublicRobotTransition:
    """Public action result with an unambiguous native-step delta."""

    observation: PublicRobotObservation
    simulator_steps_executed: int
    status: RobotEpisodeStatus

    def __post_init__(self) -> None:
        if not isinstance(self.observation, PublicRobotObservation):
            raise TypeError("observation must be a PublicRobotObservation")
        _non_negative_int(self.simulator_steps_executed, path="simulator_steps_executed")
        if not isinstance(self.status, RobotEpisodeStatus):
            raise TypeError("status must be a RobotEpisodeStatus")

    @property
    def terminated(self) -> bool:
        return self.status.terminated

    @property
    def truncated(self) -> bool:
        return self.status.truncated

    @property
    def success(self) -> bool | None:
        return self.status.success

    @property
    def termination_reason(self) -> str | None:
        return self.status.termination_reason

    @property
    def done(self) -> bool:
        return self.status.done
