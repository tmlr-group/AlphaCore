"""Approved artifact transport, hostile input and offline installation boundaries."""

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_package_combination import artifacts, wheel  # noqa: F401

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/fetch_artifacts.py"
VALIDATOR = SCRIPT.with_name("package_combination.py")
spec = importlib.util.spec_from_file_location("fetch_artifacts", SCRIPT)
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)


@pytest.fixture
def bundle(artifacts, tmp_path):  # noqa: F811 - shared pytest fixture
    manifest_path, house, manifest = artifacts
    manifest["status"] = "approved"
    manifest_path.write_text(json.dumps(manifest))
    source = tmp_path / "offline bundle"
    source.mkdir()
    shutil.copytree(house, source / "wheels")
    shutil.copyfile(manifest_path, source / "manifest.json")
    shutil.copyfile(VALIDATOR, source / "package_combination.py")
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "manifest_sha256": fetch.sha(manifest_path.read_bytes()),
                "validator_sha256": fetch.sha(VALIDATOR.read_bytes()),
                "images": {
                    owner: f"ghcr.io/test/{owner.lower()}:approved"
                    for owner in set(fetch.OWNERS.values())
                },
            }
        )
    )
    return manifest_path, registry, source, manifest


def prepare(bundle, output, packages=("alphacore",), candidate="alphahebe"):
    manifest, registry, source, _ = bundle
    return fetch.prepare(manifest, registry, output, packages, candidate, source)


def test_offline_subset_relocation_preserves_refusals_and_candidate(bundle, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "docker", lambda *args: pytest.fail("Offline path contacted Docker"))
    output = tmp_path / "new bundle café"
    receipt = prepare(bundle, output)
    assert receipt["status"] == "prepared" and not receipt["installation_executed"]
    assert receipt["selected_packages"] == ["alphacore"]
    constraints = (output / "constraints.txt").read_text().splitlines()
    assert len(constraints) == 5
    assert not any(line.startswith("alphahebe @ ") for line in constraints)
    assert all(
        "/.not-selected/" in line for line in constraints if not line.startswith("alphacore @ ")
    )
    assert output.as_uri() in next(line for line in constraints if line.startswith("alphacore @ "))
    assert len(list((output / "wheels").iterdir())) == 1
    moved = tmp_path / "moved"
    output.rename(moved)
    newer = tmp_path / "regenerated"
    fetch.prepare(bundle[0], bundle[1], newer, ["alphacore"], bundle=moved)
    regenerated = (newer / "constraints.txt").read_text()
    assert len(regenerated.splitlines()) == 6 and newer.as_uri() in regenerated
    assert output.as_uri() not in regenerated


@pytest.mark.parametrize("problem", ["wheel", "record", "tool", "manifest", "symlink", "missing"])
def test_refuse_untrusted_bundle_without_output(bundle, tmp_path, problem):
    manifest_path, registry_path, source, manifest = bundle
    target = source / "wheels" / manifest["packages"]["alphacore"]["wheel_filename"]
    if problem == "wheel":
        target.write_bytes(target.read_bytes() + b"tampered")
    elif problem == "record":
        manifest["packages"]["alphacore"]["sha256"] = wheel(
            target, "alphacore", corrupt_record=True
        )
        manifest_path.write_text(json.dumps(manifest))
        (source / "manifest.json").write_bytes(manifest_path.read_bytes())
        registry = json.loads(registry_path.read_text())
        registry["manifest_sha256"] = fetch.sha(manifest_path.read_bytes())
        registry_path.write_text(json.dumps(registry))
    elif problem == "tool":
        marker = tmp_path / "untrusted-executed"
        (source / "package_combination.py").write_text(f"open({str(marker)!r}, 'w').write('bad')")
    elif problem == "manifest":
        (source / "manifest.json").write_bytes(b"{}")
    elif problem == "symlink":
        original = tmp_path / "external-wheel"
        target.rename(original)
        target.symlink_to(original)
    else:
        target.unlink()
    output = tmp_path / "result"
    with pytest.raises(ValueError):
        prepare(bundle, output)
    assert not output.exists() and not (tmp_path / "untrusted-executed").exists()
    assert not list(tmp_path.glob("alpha-artifacts-*"))


def test_existing_output_and_invalid_selection_fail_before_network(bundle, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "docker", lambda *args: pytest.fail("Invalid request used network"))
    output = tmp_path / "existing"
    output.mkdir()
    marker = output / "user-file"
    marker.write_text("preserve")
    with pytest.raises(ValueError, match="new directory"):
        prepare(bundle, output)
    assert marker.read_text() == "preserve"
    with pytest.raises(ValueError, match="Candidate cannot"):
        prepare(bundle, tmp_path / "conflict", candidate="alphacore")
    with pytest.raises(ValueError, match="known first-party"):
        prepare(bundle, tmp_path / "unknown", packages=["some-package"])


def test_registry_resolution_checks_every_owner_before_publishing(bundle, tmp_path, monkeypatch):
    manifest, registry, source, _ = bundle
    calls = []

    def retrieve(reference, destination):
        calls.append(reference)
        shutil.copytree(source, destination)
        return {
            "reference": reference,
            "image_id": "sha256:" + "a" * 64,
            "container_started": False,
        }

    monkeypatch.setattr(fetch, "retrieve_image", retrieve)
    output = tmp_path / "fetched"
    report = fetch.prepare(manifest, registry, output, ["alphacore", "alphadiana"], "alphahebe")
    assert len(calls) == 2 and len(report["images"]) == 2
    assert report["verification"]["selected_packages"] == ["alphacore", "alphadiana"]


def test_stopped_transport_container_removed_after_copy_failure(tmp_path, monkeypatch):
    commands = []

    def docker(*args, **kwargs):
        commands.append(args)
        if args[:2] == ("image", "inspect"):
            return "sha256:" + "a" * 64
        if args[0] == "create":
            return "b" * 64
        if args[0] == "cp":
            raise ValueError("copy failed")
        return ""

    monkeypatch.setattr(fetch, "docker", docker)
    with pytest.raises(ValueError, match="copy failed"):
        fetch.retrieve_image("ghcr.io/test/core:approved", tmp_path / "payload")
    name = next(command[2] for command in commands if command[0] == "create")
    assert commands[-1] == ("rm", "-f", "-v", name)
    assert not any(command[0] in {"run", "start"} for command in commands)


@pytest.mark.parametrize(
    "error", [subprocess.TimeoutExpired("docker create", 300), KeyboardInterrupt()]
)
def test_ambiguous_create_reclaims_preassigned_name(bundle, tmp_path, monkeypatch, error):
    owned = set()

    def docker(*args, **kwargs):
        if args[:2] == ("image", "inspect"):
            return "sha256:" + "a" * 64
        if args[0] == "create":
            assert args[1] == "--name"
            owned.add(args[2])
            raise error
        if args[0] == "rm":
            assert kwargs["allow_missing"] is True
            owned.remove(args[-1])
        return ""

    monkeypatch.setattr(fetch, "docker", docker)
    with pytest.raises(type(error)) as raised:
        fetch.retrieve_image("ghcr.io/test/core:approved", tmp_path / "payload")
    assert raised.value is error and not owned


def test_real_cli_rejects_manifest_change_before_retrieval(bundle, tmp_path):
    manifest, registry, source, _ = bundle
    manifest.write_bytes(manifest.read_bytes() + b" ")
    output = tmp_path / "result"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(SCRIPT),
            "--manifest",
            str(manifest),
            "--registry",
            str(registry),
            "--output",
            str(output),
            "--packages",
            "alphacore",
            "--bundle",
            str(source),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1 and "manifest hash mismatch" in result.stderr
    assert not output.exists()


def test_checked_in_manifest_and_validator_are_hash_bound():
    repo = SCRIPT.parents[1]
    raw, manifest, registry = fetch.load_inputs(
        repo / "release/combination.json", repo / "release/registry.json"
    )
    assert manifest["status"] == "approved"
    assert hashlib.sha256(raw).hexdigest() == registry["manifest_sha256"]
    validator = subprocess.check_output(
        [
            "git",
            "-C",
            str(repo),
            "show",
            f"{manifest['packages']['alphacore']['source']['revision']}:scripts/package_combination.py",
        ]
    )
    assert fetch.sha(validator) == registry["validator_sha256"]
