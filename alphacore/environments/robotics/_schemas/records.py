# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Backend-level robotics execution records exchanged across transports."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from alphacore.artifacts.schemas import ArtifactRef
from alphacore.environments.robotics._schemas.validation import (
    _freeze_json_value,
    _freeze_mapping,
    _freeze_refs,
    _non_empty,
    _non_negative_int,
    _require_int,
    _require_sequence,
)
from alphacore.readonly_mapping import _thaw_json


@dataclass(frozen=True, slots=True)
class EpisodeResetContext:
    """Evaluator-selected reset identity for one scheduled robot episode."""

    episode_id: str
    initial_state_index: int
    simulator_seed: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "episode_id", _non_empty(self.episode_id, path="$.episode_id"))
        for name in ("initial_state_index", "simulator_seed"):
            _non_negative_int(getattr(self, name), path=f"$.{name}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "initial_state_index": self.initial_state_index,
            "simulator_seed": self.simulator_seed,
        }


@dataclass(frozen=True, slots=True)
class RobotTask:
    """One prepared benchmark task passed to a robot backend."""

    task_id: str
    benchmark: str
    instruction: str
    # Required and non-empty like the other identity fields: #260 makes the
    # environment version a build-time input every backend validates against,
    # so an empty value only defers the failure to reset time.
    environment_version: str
    backend_metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("task_id", "benchmark", "instruction", "environment_version"):
            object.__setattr__(self, name, _non_empty(getattr(self, name), path=f"$.{name}"))
        object.__setattr__(
            self,
            "backend_metadata",
            _freeze_mapping(self.backend_metadata, path="$.backend_metadata"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "benchmark": self.benchmark,
            "instruction": self.instruction,
            "environment_version": self.environment_version,
            "backend_metadata": _thaw_json(self.backend_metadata),
        }

    def copy(self, **changes: Any) -> RobotTask:
        return replace(
            self,
            **{"backend_metadata": _thaw_json(self.backend_metadata), **changes},
        )


@dataclass(frozen=True, slots=True)
class RobotObservation:
    """One backend observation with transport-independent artifact references."""

    state: Any
    artifact_refs: tuple[ArtifactRef, ...] = ()
    timestamp: str = ""
    backend_metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "state", _freeze_json_value(self.state, path="$.state"))
        if not isinstance(self.timestamp, str):
            raise TypeError("$.timestamp must be a string")
        object.__setattr__(self, "artifact_refs", _freeze_refs(self.artifact_refs))
        object.__setattr__(
            self,
            "backend_metadata",
            _freeze_mapping(self.backend_metadata, path="$.backend_metadata"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": _thaw_json(self.state),
            "artifact_refs": [ref.model_dump(mode="json") for ref in self.artifact_refs],
            "timestamp": self.timestamp,
            "backend_metadata": _thaw_json(self.backend_metadata),
        }

    def copy(self, **changes: Any) -> RobotObservation:
        return replace(
            self,
            **{
                "state": _thaw_json(self.state),
                "backend_metadata": _thaw_json(self.backend_metadata),
                **changes,
            },
        )


@dataclass(frozen=True, slots=True)
class RobotGroundedPoint:
    """One current-observation pixel grounded in the backend's world frame."""

    camera: str
    pixel_x: int
    pixel_y: int
    image_width: int
    image_height: int
    depth_m: float
    world_xyz: tuple[float, float, float] | Sequence[float]
    steps_used: int
    observation_timestamp: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "camera", _non_empty(self.camera, path="$.camera"))
        for name in ("pixel_x", "pixel_y", "image_width", "image_height", "steps_used"):
            _require_int(getattr(self, name), path=f"$.{name}")
        if self.image_width < 1 or self.image_height < 1:
            raise ValueError("$.image_width and $.image_height must be positive")
        if not 0 <= self.pixel_x < self.image_width or not 0 <= self.pixel_y < self.image_height:
            raise ValueError("$.pixel must lie inside the current camera image")
        if self.steps_used < 0:
            raise ValueError("$.steps_used must be non-negative")
        depth = float(self.depth_m)
        if not math.isfinite(depth) or depth <= 0:
            raise ValueError("$.depth_m must be finite and positive")
        _require_sequence(self.world_xyz, message="$.world_xyz must be a three-value sequence")
        world = tuple(float(value) for value in self.world_xyz)
        if len(world) != 3 or any(not math.isfinite(value) for value in world):
            raise ValueError("$.world_xyz must contain three finite values")
        if not isinstance(self.observation_timestamp, str):
            raise TypeError("$.observation_timestamp must be a string")
        object.__setattr__(self, "depth_m", depth)
        object.__setattr__(self, "world_xyz", world)

    def to_dict(self) -> dict[str, Any]:
        return {
            "camera": self.camera,
            "pixel": {"x": self.pixel_x, "y": self.pixel_y},
            "image_size": {"width": self.image_width, "height": self.image_height},
            "depth_m": self.depth_m,
            "world_xyz": list(self.world_xyz),
            "frame": "world",
            "episode_steps_used": self.steps_used,
            "observation_timestamp": self.observation_timestamp,
        }


@dataclass(frozen=True, slots=True)
class RobotResetResult:
    """Initial observation and backend provenance returned by ``reset``."""

    observation: RobotObservation
    info: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.observation, RobotObservation):
            raise TypeError("observation must be a RobotObservation")
        object.__setattr__(self, "info", _freeze_mapping(self.info, path="$.info"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation": self.observation.to_dict(),
            "info": _thaw_json(self.info),
        }

    def copy(self, **changes: Any) -> RobotResetResult:
        return replace(self, **{"info": _thaw_json(self.info), **changes})


@dataclass(frozen=True, slots=True)
class RobotTransition:
    """Result of one native Action with cumulative post-action ``steps_used``."""

    observation: RobotObservation
    steps_used: int
    terminated: bool
    truncated: bool
    success: bool | None
    termination_reason: str | None = None
    info: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.observation, RobotObservation):
            raise TypeError("observation must be a RobotObservation")
        _non_negative_int(self.steps_used, path="steps_used")
        for name in ("terminated", "truncated"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"{name} must be a bool")
        if self.success is not None and not isinstance(self.success, bool):
            raise TypeError("success must be a bool or None")
        if self.success is not None and not self.done:
            # success is three-valued: unknown (None) until the environment
            # decides. A definitive False mid-episode would make consumers
            # misreport a still-running run as failed.
            raise ValueError("success requires a terminal transition")
        if self.done and self.termination_reason is None:
            raise ValueError("a terminal transition requires termination_reason")
        if not self.done and self.termination_reason is not None:
            raise ValueError("a non-terminal transition cannot have termination_reason")
        if self.termination_reason is not None:
            object.__setattr__(
                self,
                "termination_reason",
                _non_empty(self.termination_reason, path="$.termination_reason"),
            )
        object.__setattr__(self, "info", _freeze_mapping(self.info, path="$.info"))

    @property
    def done(self) -> bool:
        """Return whether the backend ended the episode for any reason."""

        return self.terminated or self.truncated

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation": self.observation.to_dict(),
            "steps_used": self.steps_used,
            "terminated": self.terminated,
            "truncated": self.truncated,
            "success": self.success,
            "termination_reason": self.termination_reason,
            "info": _thaw_json(self.info),
        }

    def copy(self, **changes: Any) -> RobotTransition:
        return replace(self, **{"info": _thaw_json(self.info), **changes})
