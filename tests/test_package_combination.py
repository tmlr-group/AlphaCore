"""Repository tooling: real offline pip and hostile artifact/manifest contracts."""

import base64
import csv
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import venv
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/package_combination.py"
spec = importlib.util.spec_from_file_location("package_combination", SCRIPT)
combination = importlib.util.module_from_spec(spec)
spec.loader.exec_module(combination)


def wheel(
    path, name, version="0.1.0", *, dependencies=(), metadata_name=None, corrupt_record=False
):
    info = f"{name.replace('-', '_')}-{version}.dist-info"
    metadata = (
        f"Metadata-Version: 2.1\nName: {metadata_name or name}\nVersion: {version}\n"
        "Requires-Python: >=3.10\n"
    )
    metadata += "".join(f"Requires-Dist: {item}\n" for item in dependencies)
    files = {
        f"{name.replace('-', '_')}/__init__.py": b"VALUE = 'approved'\n",
        f"{info}/METADATA": metadata.encode(),
        f"{info}/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: combination-test\n"
            b"Root-Is-Purelib: true\nTag: py3-none-any\n"
        ),
    }
    rows = []
    for member, content in files.items():
        checksum = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
        rows.append((member, "sha256=" + checksum, str(len(content))))
    if corrupt_record:
        rows[0] = (rows[0][0], "sha256=wrong", rows[0][2])
    rows.append((f"{info}/RECORD", "", ""))
    record = io.StringIO()
    csv.writer(record, lineterminator="\n").writerows(rows)
    files[f"{info}/RECORD"] = record.getvalue().encode()
    with zipfile.ZipFile(path, "w") as archive:
        for member, content in files.items():
            archive.writestr(member, content)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def artifacts(tmp_path):
    house = tmp_path / "wheel house"
    house.mkdir()
    manifest = {
        "schema_version": 1,
        "combination_id": "test-combination",
        "status": "candidate",
        "packages": {},
    }
    for name, (repo, subdirectory) in combination.OWNERS.items():
        filename = f"{name.replace('-', '_')}-0.1.0-py3-none-any.whl"
        sha256 = wheel(house / filename, name)
        manifest["packages"][name] = {
            "version": "0.1.0",
            "wheel_filename": filename,
            "sha256": sha256,
            "source": {
                "repository": f"https://github.com/tmlr-group/{repo}",
                "revision": "a" * 40,
                "subdirectory": subdirectory,
            },
        }
    path = tmp_path / "combination.json"
    path.write_text(json.dumps(manifest))
    return path, house, manifest


def save(path, manifest):
    path.write_text(json.dumps(manifest))


def run(*args, check=True):
    return subprocess.run([str(arg) for arg in args], text=True, capture_output=True, check=check)


@pytest.mark.parametrize("moved", [False, True])
def test_validate_and_export_bind_all_six(artifacts, tmp_path, moved):
    path, house, manifest = artifacts
    if moved:
        for name, directory in combination.MOVED_SUBDIRECTORIES.items():
            manifest["packages"][name]["source"]["subdirectory"] = directory
        save(path, manifest)
    approved, report = combination.validate(path, house)
    assert report["manifest_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert set(report["packages"]) == set(combination.OWNERS)
    output = tmp_path / "constraints.txt"
    assert (
        combination.main(["export", str(path), "--wheelhouse", str(house), "--output", str(output)])
        == 0
    )
    text = output.read_text()
    for name, item in manifest["packages"].items():
        assert f"{name} @ " in text
        assert f"#sha256={item['sha256']}" in text
    assert "%20" in text
    assert approved == manifest
    assert (
        combination.main(["export", str(path), "--wheelhouse", str(house), "--output", str(output)])
        == 1
    )


def test_robotics_export_binds_required_providers_after_relocation(artifacts, tmp_path):
    path, house, manifest = artifacts
    selected = set(combination.ROBOTICS_PROVIDERS.values())
    for name, item in manifest["packages"].items():
        if name not in selected:
            (house / item["wheel_filename"]).unlink()
    for index in range(2):
        output = tmp_path / f"robotics-{index}.json"
        receipt = tmp_path / f"receipt-{index}.json"
        assert (
            combination.main(
                [
                    "export",
                    str(path),
                    "--wheelhouse",
                    str(house),
                    "--format",
                    "robotics",
                    "--output",
                    str(output),
                    "--report",
                    str(receipt),
                ]
            )
            == 0
        )
        exported = json.loads(output.read_text())
        assert exported["combination_id"] == manifest["combination_id"]
        assert exported["manifest_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert set(exported["components"]) == {"core", "cli", "diana"}
        for component, name in combination.ROBOTICS_PROVIDERS.items():
            item = manifest["packages"][name]
            assert exported["components"][component] == {
                "wheel": str((house / item["wheel_filename"]).resolve()),
                "sha256": item["sha256"],
                "revision": item["source"]["revision"],
            }
        report = json.loads(receipt.read_text())
        assert report["selected_packages"] == sorted(selected)
        assert not report["full_combination"]
        if index == 0:
            relocated = tmp_path / "relocated wheels café"
            house.rename(relocated)
            house = relocated


@pytest.mark.parametrize("change", ["tamper", "missing", "record", "revision", "metadata"])
def test_robotics_export_refuses_invalid_inputs_without_output(artifacts, tmp_path, change):
    path, house, manifest = artifacts
    package = manifest["packages"]["alphadiana"]
    artifact = house / package["wheel_filename"]
    if change == "tamper":
        artifact.write_bytes(artifact.read_bytes() + b"changed")
    elif change == "missing":
        artifact.unlink()
    elif change == "record":
        package["sha256"] = wheel(artifact, "alphadiana", corrupt_record=True)
    elif change == "metadata":
        package["sha256"] = wheel(artifact, "alphadiana", metadata_name="foreign")
    else:
        # Even unselected entries must retain a valid complete source manifest.
        manifest["packages"]["alphahebe"]["source"]["revision"] = "latest"
    save(path, manifest)
    output = tmp_path / "robotics.json"
    receipt = tmp_path / "receipt.json"
    assert (
        combination.main(
            [
                "export",
                str(path),
                "--wheelhouse",
                str(house),
                "--format",
                "robotics",
                "--output",
                str(output),
                "--report",
                str(receipt),
            ]
        )
        == 1
    )
    assert not output.exists() and not receipt.exists()


@pytest.mark.parametrize("command", ["validate", "install", "export"])
def test_robotics_export_rejects_conflicting_cli_options(artifacts, tmp_path, command):
    path, house, _ = artifacts
    args = [command, str(path), "--wheelhouse", str(house), "--format", "robotics"]
    if command == "export":
        args.extend(["--packages", "alphacore", "--output", str(tmp_path / "output.json")])
    if command == "install":
        args.extend(["--python", sys.executable])
    with pytest.raises(SystemExit) as error:
        combination.main(args)
    assert error.value.code == 2


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "unknown",
        "short_revision",
        "wrong_repo",
        "wrong_subdirectory",
        "path_escape",
        "wrong_version",
        "duplicate_key",
    ],
)
def test_reject_invalid_manifest(artifacts, change):
    path, house, manifest = artifacts
    package = manifest["packages"]["alphacore"]
    if change == "missing":
        del manifest["packages"]["alphahebe"]
    elif change == "unknown":
        manifest["packages"]["foreign"] = package
    elif change == "short_revision":
        package["source"]["revision"] = "a" * 7
    elif change == "wrong_repo":
        package["source"]["repository"] = "https://example.com/other"
    elif change == "wrong_subdirectory":
        package["source"]["subdirectory"] = "apps/cli"
    elif change == "path_escape":
        package["wheel_filename"] = "../escape.whl"
    elif change == "wrong_version":
        package["version"] = "0.2.0"
    save(path, manifest)
    if change == "duplicate_key":
        path.write_text(
            path.read_text().replace(
                '"schema_version": 1', '"schema_version": 1, "schema_version": 1'
            )
        )
    with pytest.raises(combination.InvalidCombination):
        combination.validate(path, house)


@pytest.mark.parametrize(
    "change", ["missing", "tamper", "metadata", "record", "mixed_combination", "symlink"]
)
def test_reject_wheel_before_install(artifacts, change, monkeypatch):
    path, house, manifest = artifacts
    package = manifest["packages"]["alphacore"]
    artifact = house / package["wheel_filename"]
    if change == "missing":
        artifact.unlink()
    elif change == "tamper":
        artifact.write_bytes(artifact.read_bytes() + b"not approved")
    elif change == "metadata":
        package["sha256"] = wheel(artifact, "alphacore", metadata_name="foreign")
    elif change == "record":
        package["sha256"] = wheel(artifact, "alphacore", corrupt_record=True)
    elif change == "mixed_combination":
        package["sha256"] = manifest["packages"]["alphahebe"]["sha256"]
    else:
        target = house / "saved.whl"
        artifact.rename(target)
        artifact.symlink_to(target)
    save(path, manifest)
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: pytest.fail("No process before artifact validation")
    )
    assert (
        combination.main(
            ["install", str(path), "--wheelhouse", str(house), "--python", sys.executable]
        )
        == 1
    )


def test_real_offline_install_constraints_and_same_version_replacement(artifacts, tmp_path):
    path, house, manifest = artifacts
    environment = tmp_path / "environment"
    venv.create(environment, with_pip=True, symlinks=sys.platform != "win32")
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    approved, report = combination.validate(path, house)
    combination.install(approved, report, house, python)
    assert report["status"] == "installed"
    assert set(report["installed"]) == set(combination.OWNERS)
    origin = Path(report["installed"]["alphacore"]["origin"])
    source = origin / "alphacore/__init__.py"
    source.write_text("VALUE = 'same-version-unapproved'\n")
    combination.install(approved, report, house, python)
    assert source.read_text() == "VALUE = 'approved'\n"
    # All Alpha constraints remain local even when a higher version is available.
    wheel(house / "alphacore-9.0.0-py3-none-any.whl", "alphacore", "9.0.0")
    constraints = tmp_path / "constraints.txt"
    constraints.write_text(combination.requirements(approved, house))
    result = run(
        python,
        "-I",
        "-m",
        "pip",
        "--isolated",
        "install",
        "--no-index",
        "--find-links",
        house,
        "-c",
        constraints,
        "alphacore==9.0.0",
        check=False,
    )
    assert result.returncode != 0
    assert "ResolutionImpossible" in result.stderr
    # A fresh install using the export as constraints verifies its URL hashes.
    run(python, "-I", "-m", "pip", "--isolated", "uninstall", "-y", "alphacore")
    core_wheel = house / manifest["packages"]["alphacore"]["wheel_filename"]
    core_wheel.write_bytes(core_wheel.read_bytes() + b"changed")
    result = run(
        python,
        "-I",
        "-m",
        "pip",
        "--isolated",
        "install",
        "--no-index",
        "-c",
        constraints,
        "alphacore",
        check=False,
    )
    assert result.returncode != 0
    assert "DO NOT MATCH THE HASHES" in result.stderr


def test_incompatible_first_party_requirements_fail_before_mutation(artifacts, tmp_path):
    path, house, manifest = artifacts
    package = manifest["packages"]["alphahebe"]
    package["sha256"] = wheel(
        house / package["wheel_filename"], "alphahebe", dependencies=("alphacore>=9",)
    )
    save(path, manifest)
    environment = tmp_path / "environment"
    venv.create(environment, with_pip=True, symlinks=sys.platform != "win32")
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    approved, report = combination.validate(path, house)
    with pytest.raises(subprocess.CalledProcessError):
        combination.install(approved, report, house, python)
    result = run(python, "-I", "-m", "pip", "--isolated", "list", "--format=json")
    assert not set(combination.OWNERS) & {item["name"] for item in json.loads(result.stdout)}


def test_optional_build_settings_are_exact_provenance_not_a_builder(artifacts):
    path, house, manifest = artifacts
    manifest["build"] = {
        "python": "3.13.18",
        "uv": "0.13.7",
        "setuptools": "84.2.1",
        "source_date_epoch": 1700000000,
        "pythonhashseed": 0,
    }
    save(path, manifest)
    assert combination.validate(path, house)[0]["build"] == manifest["build"]
    manifest["build"]["setuptools"] = ">=84"
    save(path, manifest)
    with pytest.raises(combination.InvalidCombination, match="exact version"):
        combination.validate(path, house)


@pytest.mark.parametrize("dependency", ["local", "remote", "inactive_remote"])
def test_direct_ordinary_dependency_is_refused_without_mutation(artifacts, tmp_path, dependency):
    path, house, manifest = artifacts
    ordinary = tmp_path / "ordinary_dep-0.1.0-py3-none-any.whl"
    wheel(ordinary, "ordinary-dep")
    references = {
        "local": f"ordinary-dep @ {ordinary.as_uri()}",
        "remote": "ordinary-dep @ https://invalid.example/ordinary_dep-0.1.0-py3-none-any.whl",
        "inactive_remote": (
            "ordinary-dep @ https://invalid.example/ordinary_dep-0.1.0-py3-none-any.whl"
            " ; extra == 'unused'"
        ),
    }
    package = manifest["packages"]["alphahebe"]
    package["sha256"] = wheel(
        house / package["wheel_filename"], "alphahebe", dependencies=(references[dependency],)
    )
    save(path, manifest)
    environment = tmp_path / "environment"
    venv.create(environment, with_pip=True, symlinks=sys.platform != "win32")
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    approved, report = combination.validate(path, house)
    if dependency == "inactive_remote":
        combination.install(approved, report, house, python)
        assert report["status"] == "installed"
        return
    with pytest.raises((combination.InvalidCombination, subprocess.CalledProcessError)) as raised:
        combination.install(approved, report, house, python)
    assert "-c" in raised.value.cmd  # Refused before invoking pip's resolver.
    assert combination.DEPENDENCY_PREFLIGHT in raised.value.cmd
    result = run(python, "-I", "-m", "pip", "--isolated", "list", "--format=json")
    assert not set(combination.OWNERS) & {item["name"] for item in json.loads(result.stdout)}


def test_resolver_plan_cannot_add_ordinary_or_changed_artifacts(artifacts):
    _path, house, manifest = artifacts
    package = manifest["packages"]["alphacore"]
    item = {
        "metadata": {"name": "alphacore", "version": package["version"]},
        "download_info": {
            "url": (house / package["wheel_filename"]).as_uri(),
            "archive_info": {"hashes": {"sha256": package["sha256"]}},
        },
    }
    plan = {"version": "1", "install": [item]}
    assert combination.check_install_plan(plan, manifest, house) == ["alphacore"]
    item["metadata"]["name"] = "ordinary-dep"
    with pytest.raises(combination.InvalidCombination, match="ordinary package"):
        combination.check_install_plan(plan, manifest, house)
    item["metadata"]["name"] = "alphacore"
    item["download_info"]["archive_info"]["hashes"]["sha256"] = "0" * 64
    with pytest.raises(combination.InvalidCombination, match="differs"):
        combination.check_install_plan(plan, manifest, house)


def test_subset_exports_close_unselected_provider_even_if_already_installed(artifacts, tmp_path):
    path, house, manifest = artifacts
    environment = tmp_path / "environment"
    venv.create(environment, with_pip=True, symlinks=sys.platform != "win32")
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    approved, report = combination.validate(path, house)
    combination.install(approved, report, house, python)
    selected = {"alphacore", "alphahebe"}
    for name, package in manifest["packages"].items():
        if name not in selected:
            (house / package["wheel_filename"]).unlink()
    approved, report = combination.validate(path, house, selected)
    assert report["selected_packages"] == sorted(selected)
    assert report["full_combination"] is False
    constraints = tmp_path / "subset.txt"
    constraints.write_text(combination.requirements(approved, house, selected))
    result = run(
        python,
        "-I",
        "-m",
        "pip",
        "--isolated",
        "install",
        "--no-index",
        "-c",
        constraints,
        "alphadiana",
        check=False,
    )
    assert result.returncode != 0 and ".not-selected" in result.stderr
    # An undeclared transitive first-party provider also fails with no index lookup.
    item = manifest["packages"]["alphahebe"]
    item["sha256"] = wheel(
        house / item["wheel_filename"], "alphahebe", dependencies=("alphadiana>=0.1",)
    )
    save(path, manifest)
    constraints.write_text(combination.requirements(manifest, house, selected))
    result = run(
        python,
        "-I",
        "-m",
        "pip",
        "--isolated",
        "install",
        "--no-index",
        "-c",
        constraints,
        "alphahebe",
        check=False,
    )
    assert result.returncode != 0 and ".not-selected" in result.stderr
    missing = house / ".not-selected"
    missing.mkdir()
    (missing / manifest["packages"]["alphadiana"]["wheel_filename"]).touch()
    with pytest.raises(combination.InvalidCombination, match="must be absent"):
        combination.requirements(manifest, house, selected)
