"""Measure the Core code actually loaded by a consumer.

This evidence does not certify a trusted release. Consumers decide which frozen
identity they accept; a Git revision alone never covers dirty or wheel content.
"""

import base64
import csv
import hashlib
import importlib.metadata
import io
import json
import os
import re
import subprocess
from pathlib import Path
from types import ModuleType
from urllib.parse import unquote, urlparse

from alphacore import __version__
from alphacore.storage.hashing import file_sha256

_CORE_SUBPROJECTS = frozenset({"interfaces", "serving"})


class PackageIdentityError(ValueError):
    """An installed distribution does not account for the package being run."""


def _package_files(
    package: Path, *, source_projects: frozenset[str] = frozenset()
) -> dict[str, str]:
    files = {}
    for directory, subdirectories, filenames in os.walk(package):
        parent = Path(directory)
        excluded = source_projects if parent == package else ()
        subdirectories[:] = [
            name for name in subdirectories if name != "__pycache__" and name not in excluded
        ]
        for name in filenames:
            path = parent / name
            if path.suffix not in {".pyc", ".pyo"} and path.is_file():
                files[path.relative_to(package).as_posix()] = file_sha256(path)
    return dict(sorted(files.items()))


def _content_digest(files: dict[str, str]) -> str:
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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
    A source project can also contain independently packaged applications.
    Paths are relative and sorted, so identical source and wheel content have the
    same digest. Origin and Git state remain separate evidence. Call when binding
    a run, not on every token or tool invocation; the result is deliberately not
    cached because an editable checkout can change during development.
    """
    package = Path(__file__).resolve().parent.parent
    checkout = _checkout_identity(package)
    is_source = checkout["revision"] is not None
    if not is_source:
        try:
            editable_root = _editable_root(importlib.metadata.distribution("alphacore"))
        except (importlib.metadata.PackageNotFoundError, ValueError):
            editable_root = None
        is_source = editable_root is not None and package == editable_root / "alphacore"
    projects = _CORE_SUBPROJECTS if is_source else frozenset()
    files = _package_files(package, source_projects=projects)
    return {
        "schema_version": 1,
        "component": "alphacore",
        "version": __version__,
        "package_origin": str(package),
        "package_sha256": _content_digest(files),
        "files": files,
        **checkout,
    }


def _editable_root(distribution) -> Path | None:
    direct_url = distribution.read_text("direct_url.json")
    try:
        source = json.loads(direct_url) if direct_url else {}
        editable = source.get("dir_info", {}).get("editable", False)
    except (ValueError, TypeError, AttributeError) as error:
        raise PackageIdentityError("Invalid distribution direct_url metadata") from error
    if not editable:
        return None
    url = urlparse(source.get("url", ""))
    if url.scheme != "file" or url.netloc not in {"", "localhost"}:
        raise PackageIdentityError("Editable distribution must declare a local source")
    return Path(unquote(url.path)).resolve()


def _distribution_name(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def _verify_wheel_files(distribution, package: Path, files: dict[str, str]) -> None:
    entries = {}
    record = distribution.read_text("RECORD")
    if not record:
        raise PackageIdentityError("Installed distribution has no RECORD")
    # Distribution.files filters missing paths on some Python versions. Read the
    # original inventory so deleting a resource cannot make verification pass.
    for row in csv.reader(io.StringIO(record)):
        if len(row) != 3:
            raise PackageIdentityError("Malformed installed file RECORD")
        name, recorded_hash, recorded_size = row
        located = Path(distribution.locate_file(name))
        location = located.parent.resolve() / located.name
        try:
            relative = location.relative_to(package).as_posix()
        except ValueError:
            continue
        if "__pycache__" in Path(relative).parts or Path(relative).suffix in {".pyc", ".pyo"}:
            continue
        if relative in entries:
            raise PackageIdentityError(f"Duplicate installed file record: {relative}")
        entries[relative] = (recorded_hash, recorded_size)
    if set(entries) != set(files):
        missing = sorted(set(entries) - set(files))
        extra = sorted(set(files) - set(entries))
        raise PackageIdentityError(
            f"Package file inventory mismatch: missing={missing}, extra={extra}"
        )
    for relative, checksum in files.items():
        path = package / relative
        recorded_hash, recorded_size = entries[relative]
        if path.is_symlink() or not path.resolve().is_relative_to(package):
            raise PackageIdentityError(f"Installed package file escapes its package: {relative}")
        mode, separator, expected_hash = recorded_hash.partition("=")
        if not separator or mode not in {"sha256", "sha384", "sha512"}:
            raise PackageIdentityError(f"Missing or unsupported installed file hash: {relative}")
        if mode == "sha256":
            digest_bytes = bytes.fromhex(checksum)
        else:
            digest = hashlib.new(mode)
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            digest_bytes = digest.digest()
        actual = base64.urlsafe_b64encode(digest_bytes).decode("ascii").rstrip("=")
        if actual != expected_hash or recorded_size != str(path.stat().st_size):
            raise PackageIdentityError(f"Installed file differs from RECORD: {relative}")


def measure_package(package_module: ModuleType, distribution_name: str) -> dict:
    """Measure an imported package and validate its installed file ownership.

    Editable source must belong to the distribution's declared local source.
    Wheels must account for every effective package file in their RECORD. This
    checks consistency, not authenticity: a consumer must compare ``files`` to
    an independently trusted manifest before accepting a protected evaluation.
    Absolute origins are diagnostics, not portable content identities.
    """
    if not getattr(package_module, "__path__", None) or not package_module.__file__:
        raise PackageIdentityError("A regular imported package is required")
    package = Path(package_module.__file__).resolve().parent
    name = package_module.__name__
    distribution = importlib.metadata.distribution(distribution_name)
    normalized = _distribution_name(distribution_name)
    if _distribution_name(distribution.metadata["Name"] or "") != normalized:
        raise PackageIdentityError("Distribution name differs from the requested owner")
    owners = {
        _distribution_name(owner)
        for owner in importlib.metadata.packages_distributions().get(name.split(".")[0], [])
    }
    if owners != {normalized}:
        raise PackageIdentityError(f"Ambiguous package owners for {name}: {sorted(owners)}")
    source_root = _editable_root(distribution)
    if source_root is not None:
        if not package.is_relative_to(source_root):
            raise PackageIdentityError("Imported package is outside its distribution source")
        projects = _CORE_SUBPROJECTS if name == normalized == "alphacore" else frozenset()
        files = _package_files(package, source_projects=projects)
        install_kind = "source"
        checkout = _checkout_identity(package)
    else:
        files = _package_files(package)
        _verify_wheel_files(distribution, package, files)
        install_kind = "wheel"
        checkout = {"revision": None, "dirty": None}
    return {
        "schema_version": 1,
        "component": name,
        "distribution": normalized,
        "version": distribution.version,
        "package_origin": str(package),
        "package_sha256": _content_digest(files),
        "files": files,
        "install_kind": install_kind,
        "record_verified": install_kind == "wheel",
        **checkout,
    }
