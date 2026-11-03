"""Measure the Core code actually loaded by a consumer.

This evidence does not certify a trusted release. Consumers decide which frozen
identity they accept; a Git revision alone never covers dirty or wheel content.
"""

import hashlib
import json
import subprocess
from pathlib import Path

from . import __version__
from .hashing import file_sha256


def _checkout_identity(package: Path) -> dict:
    # Only a checkout owning this package may supply its revision. A wheel
    # installed inside some unrelated repository is not a checkout of Core.
    try:
        root_result = subprocess.run(
            ["git", "-C", str(package), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        root = Path(root_result.stdout.strip()).resolve()
        relative = (package / "__init__.py").relative_to(root)
        subprocess.run(
            ["git", "-C", str(root), "ls-files", "--error-unmatch", str(relative)],
            capture_output=True,
            timeout=5,
            check=True,
        )
        revision = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"revision": None, "dirty": None}
    return {"revision": revision, "dirty": bool(dirty)}


def component_identity() -> dict:
    """Return version, import origin, optional Git state, and effective file hashes.

    The content digest covers all shipped package files except Python bytecode.
    Paths are relative and sorted, so identical source and wheel content have the
    same digest. Origin and Git state remain separate evidence. Call when binding
    a run, not on every token or tool invocation; the result is deliberately not
    cached because an editable checkout can change during development.
    """
    package = Path(__file__).resolve().parent
    files = {
        path.relative_to(package).as_posix(): file_sha256(path)
        for path in sorted(package.rglob("*"))
        if path.is_file()
        and "__pycache__" not in path.relative_to(package).parts
        and path.suffix not in {".pyc", ".pyo"}
    }
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "schema_version": 1,
        "component": "alphacore",
        "version": __version__,
        "package_origin": str(package),
        "package_sha256": hashlib.sha256(encoded).hexdigest(),
        "files": files,
        **_checkout_identity(package),
    }
