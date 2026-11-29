"""Application extras admit supported Apollo and Hebe release versions."""

from pathlib import Path

import pytest
from packaging.requirements import Requirement

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


@pytest.mark.parametrize("application", ["cli", "gui"])
@pytest.mark.parametrize(
    "version,admitted",
    [
        ("0.2.9", False),
        ("0.3.0rc1", False),
        ("0.3.0", True),
        ("0.3.1", True),
        ("3.0.0", True),
        ("4.0.0.dev0", True),
        ("4.0.0.dev1", True),
        ("4.9.0", True),
        ("5.0.0.dev0", False),
        ("5.0.0", False),
    ],
)
def test_apollo_extra_admits_supported_versions(application, version, admitted):
    root = Path(__file__).resolve().parents[2]
    project = tomllib.loads(
        (root / f"alphacore/interfaces/{application}/pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    requirements = [Requirement(value) for value in project["optional-dependencies"]["apollo"]]
    apollo = next(value for value in requirements if value.name == "alphaapollo")
    assert apollo.specifier.contains(version) is admitted


@pytest.mark.parametrize("application", ["cli", "gui"])
@pytest.mark.parametrize(
    "version,admitted",
    [
        ("0.0.9", False),
        ("0.1.0rc1", False),
        ("0.1.0", True),
        ("0.1.1", True),
        ("0.2.0", True),
        ("0.2.9", True),
        ("0.3.0", False),
    ],
)
def test_hebe_extra_admits_supported_versions(application, version, admitted):
    root = Path(__file__).resolve().parents[2]
    project = tomllib.loads(
        (root / f"alphacore/interfaces/{application}/pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    requirements = [Requirement(value) for value in project["optional-dependencies"]["hebe"]]
    hebe = next(value for value in requirements if value.name == "alphahebe")
    assert hebe.specifier.contains(version) is admitted
