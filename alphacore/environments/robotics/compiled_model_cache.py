"""Content-bound MuJoCo binary cache; every lookup loads a fresh mutable model."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

__all__ = ["CompiledModelCache", "ModelLookup"]


@dataclass(frozen=True)
class ModelLookup:
    key: str | None
    model: object | None


class CompiledModelCache:
    """Cache self-contained/generated MJCF and resolvable mesh/texture assets.

    Unsupported inputs remain ordinary cache misses, with no simulator reset
    or RNG operations. Cache corruption fails explicitly instead of loading
    unchecked native bytes. No MuJoCo dependency is imported at module import.
    """

    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.stats = dict(
            hits=0,
            misses=0,
            unsupported=0,
            fingerprint_seconds=0.0,
            load_seconds=0.0,
            save_seconds=0.0,
        )

    def _key(self, xml):
        import mujoco

        started = time.monotonic()
        try:
            root = ElementTree.fromstring(xml)
            if root.tag != "mujoco" or any(
                node.tag in {"include", "plugin", "extension"} for node in root.iter()
            ):
                return None
            compiler = root.find("compiler")
            options = compiler.attrib if compiler is not None else {}
            if options.get("strippath", "false").lower() not in {"false", "0"}:
                return None
            assets = []
            for node in root.iter():
                # Cubemap faces and other multi-file forms need their own
                # resolution rules. Never cache an incompletely bound asset.
                if any(name.startswith("file") and name != "file" for name in node.attrib):
                    return None
                filename = node.get("file")
                if filename is None:
                    continue
                if node.tag not in {"mesh", "texture", "hfield", "skin"}:
                    return None
                path = Path(filename)
                if not path.is_absolute():
                    if node.tag not in {"mesh", "texture"}:
                        return None
                    directory = options.get("assetdir", "")
                    if node.tag == "mesh":
                        directory = options.get("meshdir", directory)
                    elif node.tag == "texture":
                        directory = options.get("texturedir", directory)
                    path = Path.cwd() / directory / path
                path = path.resolve()
                if not path.is_file():
                    return None
                digest = hashlib.sha256()
                with path.open("rb") as source:
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(chunk)
                assets.append((str(path), digest.hexdigest()))
            identity = dict(
                xml=xml,
                assets=sorted(assets),
                mujoco=mujoco.__version__,
                machine=platform.machine(),
                system=platform.system(),
                byteorder=sys.byteorder,
            )
            return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        finally:
            self.stats["fingerprint_seconds"] += time.monotonic() - started

    def lookup(self, xml):
        import mujoco

        key = self._key(xml)
        if key is None:
            self.stats["unsupported"] += 1
            return ModelLookup(None, None)
        path = self.directory / f"{key}.mjb"
        if not path.exists():
            self.stats["misses"] += 1
            return ModelLookup(key, None)
        started = time.monotonic()
        try:
            with path.open("rb") as source:
                header = json.loads(source.readline(65536))
                data = source.read()
            if (
                header.get("version") != 1
                or header.get("key") != key
                or header.get("sha256") != hashlib.sha256(data).hexdigest()
            ):
                raise ValueError("Compiled-model cache integrity check failed")
            model = mujoco.MjModel.from_binary_path("cached.mjb", assets={"cached.mjb": data})
            self.stats["hits"] += 1
            return ModelLookup(key, model)
        finally:
            self.stats["load_seconds"] += time.monotonic() - started

    def save(self, key, model):
        if key is None:
            return
        if not isinstance(key, str) or re.fullmatch(r"[0-9a-f]{64}", key) is None:
            raise ValueError("Compiled-model cache key must be a SHA256 digest")
        import mujoco
        import numpy as np

        started = time.monotonic()
        buffer = np.empty(mujoco.mj_sizeModel(model), dtype=np.uint8)
        mujoco.mj_saveModel(model, None, buffer)
        data = buffer.tobytes()
        header = dict(version=1, key=key, sha256=hashlib.sha256(data).hexdigest())
        descriptor, temporary = tempfile.mkstemp(prefix=f".{key}.", dir=self.directory)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(json.dumps(header).encode() + b"\n")
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.directory / f"{key}.mjb")
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
            self.stats["save_seconds"] += time.monotonic() - started
