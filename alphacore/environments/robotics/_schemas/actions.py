# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Action layouts, capability matching records, and backend-neutral actions."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from alphacore.environments.robotics._schemas.validation import (
    _freeze_mapping,
    _identities,
    _non_empty,
    _require_sequence,
)
from alphacore.readonly_mapping import _thaw_json


@dataclass(frozen=True, slots=True)
class RobotActionComponent:
    """One ordered part of a native action vector."""

    name: str
    width: int
    representation: str
    unit: str
    frame: str
    value_range: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        for name in ("name", "representation", "unit", "frame"):
            object.__setattr__(self, name, _non_empty(getattr(self, name), path=name))
        if isinstance(self.width, bool) or not isinstance(self.width, int) or self.width < 1:
            raise ValueError("width must be a positive integer")
        if self.value_range is None:
            return
        if not isinstance(self.value_range, tuple) or len(self.value_range) != 2:
            raise TypeError("value_range must be a two-value tuple or None")
        lower, upper = self.value_range
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in (lower, upper)
        ):
            raise ValueError("value_range must contain finite numbers")
        if lower >= upper:
            raise ValueError("value_range lower bound must be smaller than its upper bound")
        object.__setattr__(self, "value_range", (float(lower), float(upper)))

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "width": self.width,
            "representation": self.representation,
            "unit": self.unit,
            "frame": self.frame,
            "value_range": None if self.value_range is None else list(self.value_range),
        }


@dataclass(frozen=True, slots=True)
class RobotActionLayout:
    """Complete semantics of one native vector accepted by a robot controller."""

    layout_id: str
    action_kind: str
    controller_type: str
    control_mode: str
    components: tuple[RobotActionComponent, ...] | Sequence[RobotActionComponent]
    robot_ids: tuple[str, ...] | Sequence[str]
    end_effector_ids: tuple[str, ...] | Sequence[str]

    def __post_init__(self) -> None:
        for name in ("layout_id", "action_kind", "controller_type", "control_mode"):
            object.__setattr__(self, name, _non_empty(getattr(self, name), path=name))
        components = tuple(
            _require_sequence(
                self.components,
                message="components must be a sequence of RobotActionComponent values",
            )
        )
        if not components or any(not isinstance(item, RobotActionComponent) for item in components):
            raise ValueError("components must contain RobotActionComponent values")
        names = tuple(item.name for item in components)
        if len(set(names)) != len(names):
            raise ValueError("action component names must be unique")
        object.__setattr__(self, "components", components)
        object.__setattr__(self, "robot_ids", _identities(self.robot_ids, name="robot_ids"))
        object.__setattr__(
            self,
            "end_effector_ids",
            _identities(self.end_effector_ids, name="end_effector_ids"),
        )

    @property
    def dimensions(self) -> int:
        return sum(component.width for component in self.components)

    @property
    def binary_gripper_channel(self) -> tuple[int, str] | None:
        """Offset and encoding of the single end effector's native gripper command."""
        if self.action_kind != "continuous" or len(self.end_effector_ids) != 1:
            return None
        offset = 0
        for component in self.components:
            if (
                component.name == "gripper"
                and component.width == 1
                and component.representation in {"binary_close_positive", "binary_close_01"}
            ):
                return offset, component.representation
            offset += component.width
        return None

    def to_dict(self) -> dict[str, object]:
        return {
            "layout_id": self.layout_id,
            "action_kind": self.action_kind,
            "dimensions": self.dimensions,
            "controller_type": self.controller_type,
            "control_mode": self.control_mode,
            "components": [component.to_dict() for component in self.components],
            "robot_ids": list(self.robot_ids),
            "end_effector_ids": list(self.end_effector_ids),
        }


@dataclass(frozen=True, slots=True)
class RobotActionCapabilities:
    """Action facts published by one reset robot episode."""

    native_layout: RobotActionLayout | None = None
    semantic_actions: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        if self.native_layout is not None and not isinstance(self.native_layout, RobotActionLayout):
            raise TypeError("native_layout must be RobotActionLayout or None")
        if isinstance(self.semantic_actions, (str, bytes)):
            raise TypeError("semantic_actions must be a collection of strings")
        semantic_actions = frozenset(
            _non_empty(value, path="semantic action") for value in self.semantic_actions
        )
        object.__setattr__(self, "semantic_actions", semantic_actions)

    def to_dict(self) -> dict[str, object]:
        return {
            "native_layout": (None if self.native_layout is None else self.native_layout.to_dict()),
            "semantic_actions": sorted(self.semantic_actions),
        }


@dataclass(frozen=True, slots=True)
class RobotActionRequirements:
    """Action semantics required before one consumer may issue actions."""

    source: str
    native_layout: RobotActionLayout | None = None
    semantic_actions: frozenset[str] = field(default_factory=frozenset)
    declared: bool = True

    def __post_init__(self) -> None:
        _non_empty(self.source, path="source")
        if self.native_layout is not None and not isinstance(self.native_layout, RobotActionLayout):
            raise TypeError("native_layout must be RobotActionLayout or None")
        if isinstance(self.semantic_actions, (str, bytes)):
            raise TypeError("semantic_actions must be a collection of strings")
        semantic_actions = frozenset(self.semantic_actions)
        if any(not isinstance(item, str) or not item.strip() for item in semantic_actions):
            raise ValueError("semantic_actions must contain non-empty strings")
        if not isinstance(self.declared, bool):
            raise TypeError("declared must be a bool")
        if not self.declared and (self.native_layout is not None or semantic_actions):
            raise ValueError("undeclared requirements cannot contain action claims")
        object.__setattr__(self, "semantic_actions", semantic_actions)


@dataclass(frozen=True, slots=True)
class ActionCapabilityMatch:
    compatible: bool
    code: str | None = None
    reason: str | None = None
    mismatches: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.compatible:
            if self.code is not None or self.reason is not None or self.mismatches:
                raise ValueError("a compatible match cannot contain rejection details")
            return
        if not isinstance(self.code, str) or not self.code:
            raise ValueError("an incompatible match requires a code")
        if not isinstance(self.reason, str) or not self.reason:
            raise ValueError("an incompatible match requires a reason")


@dataclass(frozen=True, slots=True)
class RobotAction:
    """One backend-neutral action with provider provenance."""

    kind: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _non_empty(self.kind, path="$.kind"))
        object.__setattr__(
            self,
            "arguments",
            _freeze_mapping(self.arguments, path="$.arguments"),
        )
        object.__setattr__(
            self,
            "provenance",
            _freeze_mapping(self.provenance, path="$.provenance"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "arguments": _thaw_json(self.arguments),
            "provenance": _thaw_json(self.provenance),
        }

    def copy(self, **changes: Any) -> RobotAction:
        return replace(
            self,
            **{
                "arguments": _thaw_json(self.arguments),
                "provenance": _thaw_json(self.provenance),
                **changes,
            },
        )
