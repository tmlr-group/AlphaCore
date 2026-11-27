# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Stable import surface for transport-independent robotics records.

Implementations live in the sibling ``_schemas`` package. ``copy(**changes)``
thaws existing JSON fields; replacements must satisfy the constructor contract
and replace whole fields. Reset/transition copies reuse their typed observation
unless replaced.
"""

from alphacore.artifacts.schemas import ArtifactRef as ArtifactRef
from alphacore.environments.robotics._schemas.actions import (
    ActionCapabilityMatch,
    RobotAction,
    RobotActionCapabilities,
    RobotActionComponent,
    RobotActionLayout,
    RobotActionRequirements,
)
from alphacore.environments.robotics._schemas.projection import (
    public_camera_name_map,
    to_public_robot_observation,
)
from alphacore.environments.robotics._schemas.public import (
    PublicRobotArmState,
    PublicRobotObservation,
    PublicRobotProprioception,
    PublicRobotResetResult,
    PublicRobotRGBView,
    PublicRobotTransition,
    RobotCameraRole,
    RobotEpisodeStatus,
    RobotImageOrientation,
)
from alphacore.environments.robotics._schemas.records import (
    EpisodeResetContext,
    RobotGroundedPoint,
    RobotObservation,
    RobotResetResult,
    RobotTask,
    RobotTransition,
)
from alphacore.environments.robotics._schemas.validation import simulator_json_value

__all__ = [
    "ActionCapabilityMatch",
    "EpisodeResetContext",
    "PublicRobotArmState",
    "PublicRobotObservation",
    "PublicRobotProprioception",
    "PublicRobotResetResult",
    "PublicRobotRGBView",
    "PublicRobotTransition",
    "RobotAction",
    "RobotActionCapabilities",
    "RobotActionComponent",
    "RobotActionLayout",
    "RobotActionRequirements",
    "RobotCameraRole",
    "RobotEpisodeStatus",
    "RobotGroundedPoint",
    "RobotImageOrientation",
    "RobotObservation",
    "RobotResetResult",
    "RobotTask",
    "RobotTransition",
    "public_camera_name_map",
    "simulator_json_value",
    "to_public_robot_observation",
]
