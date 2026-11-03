"""Structural port for caller-owned durable artifact storage."""

from pathlib import Path
from typing import Any, Protocol

from alphacore.artifacts.schemas import ArtifactRef


class ArtifactWriter(Protocol):
    """Persist output without selecting a repository, retention policy or run directory."""

    def put(self, content: bytes, *, type_: str, created_by: str) -> Any: ...

    def put_file(self, path: Path, *, type_: str, created_by: str) -> Any: ...

    def ref(self, artifact: Any) -> ArtifactRef: ...
