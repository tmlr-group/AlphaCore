"""Small deeply immutable containers that remain dataclass/JSON friendly."""

from __future__ import annotations

import copy
from collections.abc import Iterator, Mapping
from types import MappingProxyType
from typing import Any


class FrozenMapping(Mapping[str, Any]):
    """Read-only mapping whose deepcopy is a plain serializable dictionary."""

    __slots__ = ("_data",)

    def __init__(self, value: Mapping[str, Any]) -> None:
        if hasattr(self, "_data"):
            raise TypeError("frozen mappings do not support reinitialization")
        if any(not isinstance(key, str) for key in value):
            raise TypeError("immutable mapping keys must be strings")
        object.__setattr__(
            self, "_data", MappingProxyType({key: _freeze(item) for key, item in value.items()})
        )

    @staticmethod
    def _immutable(*_args: object, **_kwargs: object) -> None:
        raise TypeError("frozen mappings do not support mutation")

    __setattr__ = _immutable
    __delattr__ = _immutable

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __reduce__(self) -> tuple[type[FrozenMapping], tuple[dict[str, Any]]]:
        # Reconstruct through __init__ instead of assigning to frozen slots.
        return type(self), (dict(self._data),)

    def __copy__(self) -> FrozenMapping:
        return self

    def __deepcopy__(self, memo: dict[int, object]) -> dict[str, Any]:
        return copy.deepcopy(dict(self._data), memo)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Mapping) and dict(self) == dict(other)

    def __repr__(self) -> str:
        return repr(dict(self._data))


def freeze_mapping(value: Mapping[str, Any]) -> FrozenMapping:
    if not isinstance(value, Mapping):
        raise TypeError("value must be a mapping")
    return FrozenMapping(value)


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return FrozenMapping(value)
    if isinstance(value, (tuple, list)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(item) for item in value)
    return value


def _freeze_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        # Tuples must recurse too: a tuple of dicts would otherwise keep
        # mutable members inside a "frozen" record.
        return tuple(_freeze_json(item) for item in value)
    return value


def _thaw_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json(item) for item in value]
    return copy.deepcopy(value)


__all__ = ["FrozenMapping", "freeze_mapping"]
