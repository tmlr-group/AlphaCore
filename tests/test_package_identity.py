import base64
import hashlib
import importlib.metadata
import json
from types import ModuleType

import pytest

from alphacore.identity import PackageIdentityError, measure_package


@pytest.fixture
def installed_package(tmp_path, monkeypatch):
    package = tmp_path / "subject"
    package.mkdir()
    initializer = package / "__init__.py"
    initializer.write_text('"""Subject package."""\n')
    resource = package / "config.json"
    resource.write_text('{"v":1}\n')
    metadata = tmp_path / "subject-1.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: subject\nVersion: 1.0\n")
    (metadata / "top_level.txt").write_text("subject\n")
    records = []
    for path in [initializer, resource]:
        content = path.read_bytes()
        digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
        records.append(f"{path.relative_to(tmp_path)},sha256={digest},{len(content)}")
    (metadata / "RECORD").write_text("\n".join(records) + "\n")
    distribution = importlib.metadata.PathDistribution(metadata)
    monkeypatch.setattr(importlib.metadata, "distribution", lambda name: distribution)
    monkeypatch.setattr(
        importlib.metadata, "packages_distributions", lambda: {"subject": ["subject"]}
    )
    module = ModuleType("subject")
    module.__file__ = str(initializer)
    module.__path__ = [str(package)]
    return module, package, metadata


def test_wheel_resources_and_origin_are_measured(installed_package):
    module, package, _ = installed_package
    result = measure_package(module, "subject")
    assert result["install_kind"] == "wheel"
    assert result["record_verified"] is True
    assert result["revision"] is None
    assert result["package_origin"] == str(package)
    assert set(result["files"]) == {"__init__.py", "config.json"}


@pytest.mark.parametrize("change", ["changed", "missing", "extra", "symlink"])
def test_wheel_drift_is_rejected(installed_package, change, tmp_path):
    module, package, _ = installed_package
    resource = package / "config.json"
    if change == "changed":
        resource.write_text('{"v":2}\n')
    elif change == "missing":
        resource.unlink()
    elif change == "extra":
        (package / "injected.py").write_text("injected = True\n")
    else:
        outside = tmp_path / "outside.json"
        outside.write_bytes(resource.read_bytes())
        resource.unlink()
        resource.symlink_to(outside)
    with pytest.raises(PackageIdentityError):
        measure_package(module, "subject")


def test_duplicate_distribution_owner_is_rejected(installed_package, monkeypatch):
    module, _, _ = installed_package
    monkeypatch.setattr(
        importlib.metadata, "packages_distributions", lambda: {"subject": ["subject", "other"]}
    )
    with pytest.raises(PackageIdentityError, match="Ambiguous"):
        measure_package(module, "subject")


def test_editable_origin_must_match_declared_source(installed_package, tmp_path):
    module, package, metadata = installed_package
    direct_url = metadata / "direct_url.json"
    direct_url.write_text(json.dumps({"url": tmp_path.as_uri(), "dir_info": {"editable": True}}))
    result = measure_package(module, "subject")
    assert result["install_kind"] == "source"
    assert result["record_verified"] is False
    direct_url.write_text(
        json.dumps({"url": (tmp_path / "other").as_uri(), "dir_info": {"editable": True}})
    )
    with pytest.raises(PackageIdentityError, match="outside"):
        measure_package(module, "subject")


def test_record_consistency_is_not_a_trusted_release_attestation(installed_package):
    # A forged but internally consistent RECORD can pass. The application must
    # independently compare the measured files to its pinned trusted manifest.
    module, package, metadata = installed_package
    trusted = measure_package(module, "subject")["files"]
    resource = package / "config.json"
    resource.write_text('{"v":9}\n')
    record = metadata / "RECORD"
    rows = record.read_text().splitlines()
    content = resource.read_bytes()
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
    rows[1] = f"subject/config.json,sha256={digest},{len(content)}"
    record.write_text("\n".join(rows) + "\n")
    measured = measure_package(module, "subject")
    assert measured["record_verified"] is True
    assert measured["files"] != trusted
