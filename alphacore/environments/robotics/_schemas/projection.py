# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Private-to-public robotics observation projection and camera aliasing."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from alphacore.environments.robotics._schemas.public import (
    PublicRobotArmState,
    PublicRobotObservation,
    PublicRobotProprioception,
    PublicRobotRGBView,
    RobotCameraRole,
    RobotImageOrientation,
)
from alphacore.environments.robotics._schemas.records import RobotObservation

_WRIST_KEY_MARKERS = ("eye_in_hand", "wrist")
_FIXED_KEY_MARKERS = ("agentview", "frontview")
_DIRECT_PUBLIC_CAMERA_NAMES = (
    RobotCameraRole.FIXED.value,
    RobotCameraRole.WRIST.value,
    RobotCameraRole.LEFT_WRIST.value,
    RobotCameraRole.RIGHT_WRIST.value,
)
_PUBLIC_CAMERA_ROLES = {
    role.value: role for role in RobotCameraRole if role is not RobotCameraRole.AUXILIARY
}
_PROPRIO_ALIASES: dict[str, tuple[str, ...]] = {
    "joint_positions_rad": ("robot0_joint_pos", "joint_pos"),
    "gripper_joint_positions_m": ("robot0_gripper_qpos", "gripper_qpos"),
    "gripper_closed": ("gripper_closed",),
    "end_effector_position_m": ("robot0_eef_pos", "eef_pos"),
    "end_effector_quaternion_xyzw": ("robot0_eef_quat", "eef_quat"),
    "base_position_m": ("robot0_base_pos", "base_pos"),
    "base_quaternion_xyzw": ("robot0_base_quat", "base_quat"),
    "torso_joint_positions_m": ("torso_joint_positions_m",),
    "torso_joint_limits_m": ("torso_joint_limits_m",),
    "end_effector_position_in_base_m": (
        "robot0_base_to_eef_pos",
        "base_to_eef_pos",
    ),
    "end_effector_quaternion_in_base_xyzw": (
        "robot0_base_to_eef_quat",
        "base_to_eef_quat",
    ),
}


def _camera_metadata_keys(metadata: Mapping[str, Any]) -> tuple[str, ...]:
    environment = metadata.get("environment")
    if isinstance(environment, Mapping):
        cameras = environment.get("cameras")
        if isinstance(cameras, Mapping) and cameras:
            return tuple(str(key) for key in cameras)
    cameras = metadata.get("cameras")
    if isinstance(cameras, Mapping) and cameras:
        return tuple(str(key) for key in cameras)
    return ()


def public_camera_name_map(observation: RobotObservation) -> dict[str, str]:
    """Return a deterministic public-name to Backend-key map for one observation.

    Public names are the only camera identifiers the Agent may see or supply;
    tools translate mapped names back to Backend keys before a Backend call.
    Backends that already publish the public role names (LIBERO) map them to
    themselves; Backend-owned keys following known robosuite naming conventions
    are promoted to the fixed/wrist roles; every remaining key gets a
    deterministic ``camera_view_N`` alias in sorted key order.

    This compatibility adapter has no episode lifetime. An episode owner must
    persist aliases instead when a Backend's available camera keys can change.
    """

    if not isinstance(observation, RobotObservation):
        raise TypeError("observation must be a RobotObservation")
    metadata = observation.backend_metadata
    keys = set(_camera_metadata_keys(metadata))
    roles = metadata.get("artifact_roles", {})
    if isinstance(roles, Mapping):
        keys.update(str(key) for key in roles)

    mapping: dict[str, str] = {}
    claimed: set[str] = set()
    for public_name in _DIRECT_PUBLIC_CAMERA_NAMES:
        if public_name in keys:
            mapping[public_name] = public_name
            claimed.add(public_name)
    for public_name, markers in (
        ("wrist_camera", _WRIST_KEY_MARKERS),
        ("fixed_camera", _FIXED_KEY_MARKERS),
    ):
        if public_name in mapping:
            continue
        candidates = sorted(
            key for key in keys - claimed if any(marker in key for marker in markers)
        )
        if candidates:
            mapping[public_name] = candidates[0]
            claimed.add(candidates[0])
    for index, key in enumerate(sorted(keys - claimed), start=1):
        mapping[f"camera_view_{index}"] = key
    ordered = {name: mapping[name] for name in ("fixed_camera", "wrist_camera") if name in mapping}
    ordered.update((name, mapping[name]) for name in sorted(set(mapping) - set(ordered)))
    return ordered


def _declared_image_orientation(metadata: Mapping[str, Any]) -> RobotImageOrientation | None:
    environment = metadata.get("environment")
    if not isinstance(environment, Mapping):
        return None
    declared_orientation = environment.get("image_orientation")
    if declared_orientation is None:
        return None
    try:
        return RobotImageOrientation(declared_orientation)
    except ValueError as exc:
        raise ValueError(
            "$.backend_metadata.environment.image_orientation is unsupported: "
            f"{declared_orientation!r}"
        ) from exc


def _project_proprioception(state: Any) -> PublicRobotProprioception | None:
    proprio: Mapping[str, Any] = {}
    if isinstance(state, Mapping):
        nested = state.get("proprio")
        proprio = nested if isinstance(nested, Mapping) else state
    selected = {
        public_name: next(
            (proprio[key] for key in private_names if key in proprio),
            None,
        )
        for public_name, private_names in _PROPRIO_ALIASES.items()
    }
    if not any(value is not None for value in selected.values()):
        return None
    return PublicRobotProprioception(**selected)


def to_public_robot_observation(
    observation: RobotObservation,
    *,
    camera_name_map: Mapping[str, str] | None = None,
) -> PublicRobotObservation:
    """Construct the public DTO from one private Backend observation.

    ``camera_name_map`` lets an episode owner supply its persistent
    public-to-Backend alias registry so view names stay stable for the whole
    episode; without it the per-observation compatibility map is used. Only
    views whose Backend camera key is reversible through that map are
    advertised: an image artifact with no role declaration cannot round-trip
    through inspection, grounding, or back-projection and is therefore not
    presented as a camera view.
    """

    if not isinstance(observation, RobotObservation):
        raise TypeError("observation must be a RobotObservation")

    if camera_name_map is None:
        name_map: Mapping[str, str] = public_camera_name_map(observation)
    elif isinstance(camera_name_map, Mapping):
        name_map = {str(key): str(value) for key, value in camera_name_map.items()}
    else:
        raise TypeError("camera_name_map must be a mapping or None")
    roles = observation.backend_metadata.get("artifact_roles", {})
    roles = roles if isinstance(roles, Mapping) else {}
    refs_by_id = {
        ref.id: ref for ref in observation.artifact_refs if (ref.type or "").startswith("image/")
    }
    orientation = _declared_image_orientation(observation.backend_metadata)

    # Build views forward from the role declarations: distinct roles may
    # legitimately reference the same content-addressed artifact (identical
    # fixed and wrist frames share one SHA256 ID), so the mapping must never
    # be reversed into a single-valued artifact-to-role map.
    views: list[PublicRobotRGBView] = []
    for public_name, backend_key in name_map.items():
        artifact_id = roles.get(backend_key)
        if not isinstance(artifact_id, str):
            continue
        ref = refs_by_id.get(artifact_id)
        if ref is None:
            continue
        views.append(
            PublicRobotRGBView(
                name=public_name,
                role=_PUBLIC_CAMERA_ROLES.get(public_name, RobotCameraRole.AUXILIARY),
                artifact_ref=ref,
                orientation=orientation,
            )
        )

    state = observation.state
    return PublicRobotObservation(
        rgb_views=tuple(views),
        proprioception=_project_proprioception(state),
        arms={
            name: PublicRobotArmState(**values)
            for name, values in (
                state.get("arms", {}) if isinstance(state, Mapping) else {}
            ).items()
        },
        observation_timestamp=observation.timestamp,
    )
