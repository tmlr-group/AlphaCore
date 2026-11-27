"""Publication ownership, immutable source selection and artifact-only staging."""

import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
IMAGE_REPOSITORY = "registry.example.com/project/wheels"
LEGACY_VALIDATOR = b"# Frozen validator used by the synthetic publisher test.\n"
spec = importlib.util.spec_from_file_location(
    "publish_artifacts", ROOT / "scripts/publish_artifacts.py"
)
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


def make_wheel(path, name, *, metadata_name=None):
    info = f"{name.replace('-', '_')}-0.1.0.dist-info"
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr(f"{name.replace('-', '_')}/__init__.py", "VALUE = 1\n")
        wheel.writestr(
            f"{info}/METADATA",
            f"Metadata-Version: 2.1\nName: {metadata_name or name}\nVersion: 0.1.0\n",
        )
        wheel.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    wheels = tmp_path / "qualified-wheels"
    wheels.mkdir()
    manifest = {
        "schema_version": 1,
        "combination_id": "test-release",
        "status": "approved",
        "build": publisher.BUILD.copy(),
        "packages": {},
    }
    for name, (owner, subdirectory) in publisher.PACKAGES.items():
        filename = f"{name.replace('-', '_')}-0.1.0-py3-none-any.whl"
        manifest["packages"][name] = {
            "version": "0.1.0",
            "wheel_filename": filename,
            "sha256": make_wheel(wheels / filename, name),
            "source": {
                "repository": f"https://github.com/tmlr-group/{owner}",
                "revision": "f" * 40,
                "subdirectory": subdirectory,
            },
        }
    path = tmp_path / "combination.json"
    path.write_text(json.dumps(manifest))
    return path, wheels, manifest


@pytest.mark.parametrize(
    "owner,count",
    [("AlphaCore-dev", 3), ("AlphaApollo-v3-dev", 1), ("AlphaDiana-dev", 1), ("AlphaHebe-dev", 1)],
)
def test_selects_only_repository_owned_packages(inputs, owner, count):
    path, _, _ = inputs
    _, selected = publisher.read_selection(path, f"tmlr-group/{owner}")
    assert len(selected) == count
    assert all(item["source"]["repository"].endswith("/" + owner) for item in selected.values())


@pytest.mark.parametrize("directory", ["release", "artifacts"])
def test_cli_defaults_to_manifest_in_selected_core_checkout(tmp_path, monkeypatch, directory):
    manifest = tmp_path / directory / "combination.json"
    manifest.parent.mkdir()
    manifest.touch()
    selected = []

    def stage(repo, repository, manifest_path, build_python, output, *, image_repository):
        assert image_repository == IMAGE_REPOSITORY
        selected.append(manifest_path)
        return {"status": "staged", "image": "example", "context": "context"}

    monkeypatch.setattr(publisher, "stage", stage)
    assert (
        publisher.main(
            [
                "--repository",
                "tmlr-group/AlphaCore",
                "--image-repository",
                IMAGE_REPOSITORY,
                "--repo",
                str(tmp_path),
                "--build-python",
                sys.executable,
                "--output",
                str(tmp_path / "output"),
            ]
        )
        == 0
    )
    assert selected == [manifest]


@pytest.mark.parametrize(
    "change",
    [
        "candidate",
        "historical",
        "source-owner",
        "subdirectory",
        "mutable-ref",
        "build-pin",
        "build-type",
        "missing-package",
        "duplicate-key",
    ],
)
def test_invalid_publication_inputs_are_refused(inputs, change):
    path, _, manifest = inputs
    if change in {"candidate", "historical"}:
        manifest["status"] = change
    elif change == "source-owner":
        manifest["packages"]["alphacore"]["source"]["repository"] += "-foreign"
    elif change == "subdirectory":
        manifest["packages"]["alphacore-cli"]["source"]["subdirectory"] = "../private"
    elif change == "mutable-ref":
        manifest["packages"]["alphadiana"]["source"]["revision"] = "main"
    elif change == "build-pin":
        manifest["build"]["setuptools"] = "82.0.0"
    elif change == "build-type":
        manifest["build"]["pythonhashseed"] = False
    elif change == "missing-package":
        del manifest["packages"]["alphahebe"]
    path.write_text(json.dumps(manifest))
    if change == "duplicate-key":
        path.write_text(
            path.read_text().replace(
                '"schema_version": 1', '"schema_version": 1, "schema_version": 1'
            )
        )
    with pytest.raises(publisher.InvalidPublication):
        publisher.read_selection(path, "tmlr-group/AlphaCore")


def test_foreign_repository_is_refused(inputs):
    with pytest.raises(publisher.InvalidPublication, match="Unknown repository"):
        publisher.read_selection(inputs[0], "someone/AlphaCore-dev")


@pytest.mark.parametrize("change", ["bytes", "metadata", "filename"])
def test_wheel_hash_and_metadata_refusals(inputs, tmp_path, change):
    _, wheels, manifest = inputs
    item = manifest["packages"]["alphahebe"]
    path = wheels / item["wheel_filename"]
    if change == "bytes":
        path.write_bytes(path.read_bytes() + b"tamper")
    elif change == "metadata":
        item["sha256"] = make_wheel(path, "alphahebe", metadata_name="alphadiana")
    else:
        path = Path(shutil.copyfile(path, tmp_path / "unexpected.whl"))
    with pytest.raises(publisher.InvalidPublication):
        publisher.verify_wheel(path, "alphahebe", item)


@pytest.mark.parametrize("change", ["python", "isolation", "setuptools", "uv", "extra-package"])
def test_builder_must_be_isolated_and_exact(change):
    record = {
        "implementation": "CPython",
        "python": "3.13.18",
        "isolated": True,
        "packages": {"pip": "25.0", "setuptools": "84.2.1", "uv": "0.13.7"},
    }
    if change == "python":
        record["python"] = "3.13.17"
    elif change == "isolation":
        record["isolated"] = False
    elif change == "extra-package":
        record["packages"]["alphaapollo"] = "3.1.0.dev0"
    else:
        record["packages"][change] = "0.0.0"
    with pytest.raises(publisher.InvalidPublication):
        publisher.verify_builder(record)


def prepare_repository(tmp_path, inputs, owner):
    manifest_path, wheels, manifest = inputs
    repo = tmp_path / "source repository"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.STDOUT)

    git("init", "-q")
    git("config", "user.name", "Artifact Test")
    git("config", "user.email", "artifact-test@example.invalid")
    if owner == "AlphaCore-dev":
        (repo / "scripts").mkdir()
        shutil.copyfile(
            ROOT / "scripts/package_combination.py", repo / "scripts/package_combination.py"
        )
    for name, item in manifest["packages"].items():
        if not item["source"]["repository"].endswith("/" + owner):
            continue
        directory = repo / item["source"]["subdirectory"]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "marker.json").write_text(json.dumps({"package": name}))
        git("add", ".")
        git("commit", "-qm", name)
        item["source"]["revision"] = git("rev-parse", "HEAD").decode().strip()
    # A dirty working file must not replace the immutable archive's marker.
    (repo / "marker.json").write_text('{"package":"uncommitted"}')
    manifest_path.write_text(json.dumps(manifest))
    return repo, manifest_path, wheels, manifest


def fake_backend(monkeypatch, wheels):
    """Keep real local Git/archive operations; replace only the external compiler."""
    real_run = subprocess.run
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if publisher.BUILDER_PROBE in command:
            record = {
                "implementation": "CPython",
                "python": "3.13.18",
                "isolated": True,
                "packages": {"pip": "25.0", "setuptools": "84.2.1", "uv": "0.13.7"},
            }
            return subprocess.CompletedProcess(command, 0, json.dumps(record).encode(), b"")
        if "uv" in command:
            assert "--offline" in command and "--no-build-isolation" in command
            assert "--no-sources" in command and kwargs["env"]["UV_PYTHON_DOWNLOADS"] == "never"
            source = Path(command[-1])
            name = json.loads((source / "marker.json").read_text())["package"]
            target = Path(command[command.index("--out-dir") + 1])
            target.mkdir()
            wheel = wheels / f"{name.replace('-', '_')}-0.1.0-py3-none-any.whl"
            shutil.copyfile(wheel, target / wheel.name)
            return subprocess.CompletedProcess(command, 0, b"test compiler\n", b"")
        assert command[0] == "git" and command[3] in {"rev-parse", "archive", "show"}
        if command[3] == "show":
            assert (
                command[4]
                == f"{publisher.LEGACY_VALIDATOR_REVISION}:scripts/package_combination.py"
            )
            return subprocess.CompletedProcess(command, 0, LEGACY_VALIDATOR, b"")
        return real_run(command, **kwargs)

    monkeypatch.setattr(publisher.subprocess, "run", run)
    return commands


@pytest.mark.parametrize("owner", ["AlphaCore-dev", "AlphaHebe-dev"])
@pytest.mark.parametrize("moved", [False, True])
def test_context_is_deterministic_and_uses_only_own_git_objects(
    tmp_path, inputs, monkeypatch, owner, moved
):
    original_extractall = tarfile.TarFile.extractall

    def legacy_extractall(self, path=".", members=None, *, numeric_owner=False):
        return original_extractall(self, path, members, numeric_owner=numeric_owner)

    # Some supported Python 3.10 patch releases do not accept filter=.
    # Exercise real Git archive staging with that historical method signature.
    monkeypatch.setattr(tarfile.TarFile, "extractall", legacy_extractall)
    monkeypatch.setattr(
        publisher, "LEGACY_VALIDATOR_SHA256", hashlib.sha256(LEGACY_VALIDATOR).hexdigest()
    )
    if moved:
        for name, directory in publisher.MOVED_SUBDIRECTORIES.items():
            inputs[2]["packages"][name]["source"]["subdirectory"] = directory
    repo, manifest, wheels, data = prepare_repository(tmp_path, inputs, owner)
    commands = fake_backend(monkeypatch, wheels)
    outputs = []
    for index in range(2):
        output = tmp_path / f"output-{index}"
        report = publisher.stage(
            repo,
            f"tmlr-group/{owner}",
            manifest,
            Path(sys.executable),
            output,
            image_repository=IMAGE_REPOSITORY,
        )
        assert report["status"] == "staged"
        assert report["image"] == f"{IMAGE_REPOSITORY}:{data['combination_id']}"
        assert set(report["packages"]) == {
            name
            for name, item in data["packages"].items()
            if item["source"]["repository"].endswith("/" + owner)
        }
        context = output / "context"
        assert (context / "alpha/manifest.json").read_bytes() == manifest.read_bytes()
        validator = context / "alpha/package_combination.py"
        assert validator.exists() == (owner == "AlphaCore-dev")
        if validator.exists():
            expected = publisher.VALIDATOR_SHA256 if moved else publisher.LEGACY_VALIDATOR_SHA256
            assert hashlib.sha256(validator.read_bytes()).hexdigest() == expected
            provenance = json.loads((context / "alpha/provenance.json").read_text())
            assert provenance["validation_tool_sha256"] == expected
        assert (context / "Dockerfile").read_text().startswith("FROM scratch\n")
        assert "RUN " not in (context / "Dockerfile").read_text()
        for path in context.rglob("*"):
            assert int(path.stat().st_mtime) == publisher.BUILD["source_date_epoch"]
        outputs.append(report["context_files"])
    assert outputs[0] == outputs[1]
    assert all("f" * 40 not in command for command in commands)
    assert not any(
        "clone" in command or "fetch" in command or "push" in command for command in commands
    )


@pytest.mark.parametrize(
    "kind", ["traversal", "absolute", "symlink", "hardlink", "fifo", "duplicate"]
)
def test_unsafe_source_archives_are_rejected_before_writing(tmp_path, kind):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        good = tarfile.TarInfo("safe.py")
        good.size = 4
        archive.addfile(good, io.BytesIO(b"safe"))
        entry = tarfile.TarInfo(
            {"traversal": "../outside", "absolute": "/outside", "duplicate": "safe.py"}.get(
                kind, "unsafe"
            )
        )
        if kind in {"symlink", "hardlink"}:
            entry.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
            entry.linkname = "../outside"
        elif kind == "fifo":
            entry.type = tarfile.FIFOTYPE
        archive.addfile(entry)
    destination = tmp_path / "source"
    destination.mkdir()
    with pytest.raises(publisher.InvalidPublication):
        publisher.extract_source_archive(buffer.getvalue(), destination)
    assert list(destination.iterdir()) == []
    assert not (tmp_path / "outside").exists()


def test_source_archive_preserves_executable_files_without_special_mode_bits(tmp_path):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        entry = tarfile.TarInfo("scripts/run.sh")
        entry.size = 7
        entry.mode = 0o4777
        entry.mtime = 1700000000
        archive.addfile(entry, io.BytesIO(b"exit 0\n"))
    destination = tmp_path / "source"
    destination.mkdir()
    publisher.extract_source_archive(buffer.getvalue(), destination)
    extracted = destination / "scripts/run.sh"
    assert extracted.read_bytes() == b"exit 0\n"
    assert extracted.stat().st_mode & 0o7777 == 0o755
    assert extracted.stat().st_mtime == 1700000000


def test_bad_wheel_never_stages_a_publishable_context(tmp_path, inputs, monkeypatch):
    repo, manifest, wheels, data = prepare_repository(tmp_path, inputs, "AlphaHebe-dev")
    path = wheels / data["packages"]["alphahebe"]["wheel_filename"]
    path.write_bytes(path.read_bytes() + b"different build")
    fake_backend(monkeypatch, wheels)
    output = tmp_path / "refused"
    with pytest.raises(publisher.InvalidPublication, match="SHA256 mismatch"):
        publisher.stage(
            repo,
            "tmlr-group/AlphaHebe",
            manifest,
            Path(sys.executable),
            output,
            image_repository=IMAGE_REPOSITORY,
        )
    assert not (output / "context").exists()
    assert json.loads((output / "receipt.json").read_text())["status"] == "failed"


def test_existing_output_and_wrong_workflow_owner_are_refused(tmp_path, inputs, monkeypatch):
    path, _, _ = inputs
    output = tmp_path / "already exists"
    output.mkdir()
    marker = output / "keep"
    marker.write_text("preserve")
    with pytest.raises(publisher.InvalidPublication, match="already exists"):
        publisher.stage(
            tmp_path,
            "tmlr-group/AlphaCore",
            path,
            Path(sys.executable),
            output,
            image_repository=IMAGE_REPOSITORY,
        )
    assert marker.read_text() == "preserve"
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/AlphaCore-dev")
    with pytest.raises(publisher.InvalidPublication, match="workflow owner"):
        publisher.stage(
            tmp_path,
            "tmlr-group/AlphaCore",
            path,
            Path(sys.executable),
            tmp_path / "new",
            image_repository=IMAGE_REPOSITORY,
        )


@pytest.mark.parametrize("push_exit", [0, 41])
def test_workflow_records_digest_only_after_successful_push(tmp_path, push_exit):
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/publish-artifacts.yml").read_text())
    steps = workflow["jobs"]["publish"]["steps"]
    build = next(step for step in steps if step.get("id") == "image")
    assert "docker build --platform linux/amd64 --network none" in build["run"]
    push = next(
        step for step in steps if step.get("name") == "Publish and record the registry digest"
    )
    assert push["shell"] == "bash"
    script = tmp_path / "push.sh"
    script.write_text(push["run"])
    commands = tmp_path / "bin"
    commands.mkdir()
    docker = commands / "docker"
    docker.write_text(
        "#!/bin/bash\n"
        'printf "%s\\n" "$1" >> "$CALLS"\n'
        'case "$1" in\n'
        'push) printf "fixture push output\\n"; exit "$PUSH_EXIT";;\n'
        "inspect) printf '[\"ghcr.io/example/image@sha256:fixture\"]\\n';;\n"
        "*) exit 99;;\nesac\n"
    )
    docker.chmod(0o755)
    output = tmp_path / "alpha-artifact-publication"
    output.mkdir()
    environment = dict(os.environ)
    environment.update(
        PATH=f"{commands}:/usr/bin:/bin",
        RUNNER_TEMP=str(tmp_path),
        IMAGE="ghcr.io/example/image:fixture",
        CALLS=str(tmp_path / "calls"),
        PUSH_EXIT=str(push_exit),
    )
    # Exercise the exact step under the weaker implicit Actions shell as well:
    # its own pipefail guard must preserve docker's failure across tee.
    result = subprocess.run(
        ["bash", "-e", str(script)], env=environment, capture_output=True, text=True
    )
    assert result.returncode == push_exit, result.stderr
    assert (output / "push.log").read_text() == "fixture push output\n"
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls == (["push", "inspect"] if push_exit == 0 else ["push"])
    assert (output / "registry-digests.json").exists() == (push_exit == 0)


def test_registry_side_effects_require_explicit_manual_selection():
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/publish-artifacts.yml").read_text())
    events = workflow.get("on", workflow.get(True))
    choice = events["workflow_dispatch"]["inputs"]["publish_registry"]
    assert choice["type"] == "boolean" and choice["default"] is False
    assert events["push"]["branches"] == ["main"]
    steps = workflow["jobs"]["publish"]["steps"]
    guarded = [
        step
        for step in steps
        if any(
            command in step.get("run", "")
            for command in ("docker build", "docker login", "docker push")
        )
    ]
    assert len(guarded) == 3
    assert all(
        step["if"] == "github.event_name == 'workflow_dispatch' && inputs.publish_registry"
        for step in guarded
    )
    verification = next(
        step for step in steps if "scripts/publish_artifacts.py" in step.get("run", "")
    )
    assert "if" not in verification
    evidence = next(
        step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert evidence["if"] == "always()"


@pytest.mark.parametrize(
    "image_repository",
    [
        "",
        "https://registry.example.com/wheels",
        "registry.example.com/wheels:tag",
        "user:password@registry.example.com/wheels",
        "registry.example.com/project/wheels/",
        "registry.example.com/project//wheels",
    ],
)
def test_invalid_image_repository_is_refused_before_building(tmp_path, inputs, image_repository):
    path, _, _ = inputs
    output = tmp_path / "refused"
    with pytest.raises(publisher.InvalidPublication, match="explicit image repository"):
        publisher.stage(
            tmp_path,
            "tmlr-group/AlphaCore",
            path,
            Path(sys.executable),
            output,
            image_repository=image_repository,
        )
    assert not output.exists()
