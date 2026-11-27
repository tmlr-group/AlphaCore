import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from alphacore import identity


def test_identity_measures_effective_content_without_bytecode(tmp_path, monkeypatch):
    package = tmp_path / "alphacore"
    package.mkdir()
    (package / "security").mkdir()
    (package / "security/package_verification.py").write_text("first")
    (package / "resource.json").write_text('{"v":1}')
    cache = package / "__pycache__"
    cache.mkdir()
    (cache / "identity.pyc").write_bytes(b"compiled")
    monkeypatch.setattr(identity, "__file__", str(package / "security/package_verification.py"))
    first = identity.component_identity()
    assert first["revision"] is None
    assert first["dirty"] is None
    assert first["package_origin"] == str(package)
    assert set(first["files"]) == {"security/package_verification.py", "resource.json"}
    expected = json.dumps(first["files"], sort_keys=True, separators=(",", ":")).encode()
    assert first["package_sha256"] == hashlib.sha256(expected).hexdigest()
    (cache / "identity.pyc").write_bytes(b"different compiled")
    assert identity.component_identity() == first
    (package / "resource.json").write_text('{"v":2}')
    assert identity.component_identity()["package_sha256"] != first["package_sha256"]


def test_non_core_checkout_does_not_supply_wheel_revision(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    package = tmp_path / "site-packages" / "alphacore"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    assert identity._checkout_identity(package) == {"revision": None, "dirty": None}


def test_core_source_identity_omits_nested_application_files(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").touch()
    package = tmp_path / "alphacore"
    project_files = {"interfaces/cli/pyproject.toml", "serving/pyproject.toml"}
    for relative in project_files:
        project = package / relative
        project.parent.mkdir(parents=True)
        project.touch()
    (package / "security").mkdir()
    (package / "security/package_verification.py").touch()
    monkeypatch.setattr(identity, "__file__", str(package / "security/package_verification.py"))
    direct_url = {"url": tmp_path.as_uri(), "dir_info": {"editable": True}}
    distribution = SimpleNamespace(read_text=lambda _: json.dumps(direct_url))
    monkeypatch.setattr(identity.importlib.metadata, "distribution", lambda _: distribution)

    source = identity.component_identity()
    assert set(source["files"]) == {"security/package_verification.py"}

    # A wheel installed into another project can also have a nearby pyproject.
    direct_url.pop("dir_info")
    assert set(identity.component_identity()["files"]) == {
        "security/package_verification.py",
        *project_files,
    }


def test_foundation_imports_without_business_or_ui_packages():
    code = """
import importlib.abc
import sys
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {
            'alphaapollo', 'alphadiana', 'alphahebe', 'torch', 'numpy',
            'fastapi', 'textual', 'pydantic', 'openai'
        }:
            raise AssertionError('foundation imported ' + fullname)
sys.meta_path.insert(0, Guard())
from alphacore.hashing import file_sha256
from alphacore.identity import component_identity
assert component_identity()['component'] == 'alphacore'
"""
    subprocess.run([sys.executable, "-I", "-c", code], check=True, cwd=Path.home())


def test_nested_projects_cannot_be_imported_as_foundation_modules():
    code = """
from importlib import import_module
modules = ('alphacore.interfaces.cli.src.alphacore_cli', 'alphacore.serving.src.alphacore_serving')
for module in modules:
    try:
        import_module(module)
    except ModuleNotFoundError as error:
        assert error.name and module.startswith(error.name + '.')
    else:
        raise AssertionError(module + ' is a standalone project')
"""
    repo = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-c", code], check=True, cwd=repo)
