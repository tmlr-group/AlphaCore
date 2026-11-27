# Copyright 2026 TMLR Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Boundary validation, freezing, and simulator JSON projection primitives."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

from alphacore.artifacts.schemas import ArtifactRef, require_json_value
from alphacore.readonly_mapping import _freeze_json


def _non_empty(value: object, *, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path} must be a non-empty string")
    return value


def _require_int(value: object, *, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{path} must be an int")
    return value


def _non_negative_int(value: object, *, path: str) -> int:
    number = _require_int(value, path=path)
    if number < 0:
        raise ValueError(f"{path} must be non-negative")
    return number


def _require_sequence(value: object, *, message: str) -> Sequence[Any]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise TypeError(message)
    return value


def _identities(value: object, *, name: str) -> tuple[str, ...]:
    items = _require_sequence(value, message=f"{name} must be a sequence of strings")
    normalized = tuple(_non_empty(item, path=f"{name} item") for item in items)
    if not normalized:
        raise ValueError(f"{name} must not be empty")
    if len(set(normalized)) != len(normalized):
        raise ValueError(f"{name} must contain unique identities")
    return normalized


def _finite_vector(
    value: Sequence[float],
    *,
    path: str,
    length: int | None = None,
) -> tuple[float, ...]:
    items = _require_sequence(value, message=f"{path} must be a numeric sequence")
    values: list[float] = []
    for index, item in enumerate(items):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise TypeError(f"{path}[{index}] must be numeric")
        number = float(item)
        if not math.isfinite(number):
            raise ValueError(f"{path}[{index}] must be finite")
        values.append(number)
    if length is not None and len(values) != length:
        raise ValueError(f"{path} must contain exactly {length} values")
    if length is None and not values:
        raise ValueError(f"{path} must not be empty")
    return tuple(values)


def _json_mapping(value: Mapping[str, Any], *, path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{path} must be a mapping")
    copied = deepcopy(dict(value))
    require_json_value(copied, path=path)
    return copied


def simulator_json_value(value: Any, *, path: str) -> Any:
    """Project simulator arrays/scalars into the robotics record JSON contract."""

    if hasattr(value, "tolist") and callable(value.tolist):
        value = value.tolist()
    elif hasattr(value, "item") and callable(value.item):
        value = value.item()
    if isinstance(value, Mapping):
        value = {
            str(key): simulator_json_value(item, path=f"{path}.{key}")
            for key, item in value.items()
        }
    elif isinstance(value, (tuple, list)):
        value = [simulator_json_value(item, path=f"{path}[]") for item in value]
    require_json_value(value, path=path)
    return value


def _freeze_json_value(value: Any, *, path: str) -> Any:
    copied = deepcopy(value)
    require_json_value(copied, path=path)
    return _freeze_json(copied)


def _freeze_mapping(value: Mapping[str, Any], *, path: str) -> Mapping[str, Any]:
    return _freeze_json(_json_mapping(value, path=path))


def _copy_artifact_ref(value: ArtifactRef | Mapping[str, Any], *, path: str) -> ArtifactRef:
    try:
        return (
            value.model_copy(deep=True)
            if isinstance(value, ArtifactRef)
            else ArtifactRef.model_validate(value)
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{path} is invalid: {exc}") from exc


def _freeze_refs(
    values: Sequence[ArtifactRef | Mapping[str, Any]],
) -> tuple[ArtifactRef, ...]:
    items = _require_sequence(
        values,
        message="$.artifact_refs must be a sequence of artifact references",
    )
    return tuple(
        _copy_artifact_ref(value, path=f"$.artifact_refs[{index}]")
        for index, value in enumerate(items)
    )
