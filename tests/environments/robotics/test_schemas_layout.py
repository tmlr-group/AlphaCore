"""Pin the stable-facade layout and acyclic internal package for robotics schemas."""

from __future__ import annotations

import ast
import importlib
import subprocess
import sys
from pathlib import Path

import alphacore.environments.robotics as robotics_pkg
from alphacore.environments.robotics import schemas
from alphacore.environments.robotics._schemas import (
    actions as split_actions,
)
from alphacore.environments.robotics._schemas import (
    projection as split_projection,
)
from alphacore.environments.robotics._schemas import (
    public as split_public,
)
from alphacore.environments.robotics._schemas import (
    records as split_records,
)
from alphacore.environments.robotics._schemas import (
    validation as split_validation,
)

_ROBOTICS_DIR = Path(__file__).resolve().parents[3] / "alphacore" / "environments" / "robotics"
_FACADE_PATH = _ROBOTICS_DIR / "schemas.py"
_PRIVATE_DIR = _ROBOTICS_DIR / "_schemas"
_README_PATH = _ROBOTICS_DIR / "README.md"

_EXPECTED_OWNERS = {
    "simulator_json_value": split_validation,
    "ActionCapabilityMatch": split_actions,
    "RobotAction": split_actions,
    "RobotActionCapabilities": split_actions,
    "RobotActionComponent": split_actions,
    "RobotActionLayout": split_actions,
    "RobotActionRequirements": split_actions,
    "EpisodeResetContext": split_records,
    "RobotGroundedPoint": split_records,
    "RobotObservation": split_records,
    "RobotResetResult": split_records,
    "RobotTask": split_records,
    "RobotTransition": split_records,
    "PublicRobotArmState": split_public,
    "PublicRobotObservation": split_public,
    "PublicRobotProprioception": split_public,
    "PublicRobotResetResult": split_public,
    "PublicRobotRGBView": split_public,
    "PublicRobotTransition": split_public,
    "RobotCameraRole": split_public,
    "RobotEpisodeStatus": split_public,
    "RobotImageOrientation": split_public,
    "public_camera_name_map": split_projection,
    "to_public_robot_observation": split_projection,
}


def _facade_ast_parts() -> tuple[list[ast.stmt], list[str], list[str]]:
    tree = ast.parse(_FACADE_PATH.read_text(encoding="utf-8"))
    other: list[ast.stmt] = []
    imported: list[str] = []
    exported: list[str] = []
    for index, node in enumerate(tree.body):
        if isinstance(node, ast.ImportFrom):
            imported.extend(alias.asname or alias.name for alias in node.names)
            continue
        if index == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, ast.Assign) and [
            target.id for target in node.targets if isinstance(target, ast.Name)
        ] == ["__all__"]:
            assert isinstance(node.value, ast.List)
            exported = [
                element.value
                for element in node.value.elts
                if isinstance(element, ast.Constant) and isinstance(element.value, str)
            ]
            continue
        other.append(node)
    return other, imported, exported


def test_schemas_facade_contains_only_reexports_and_matches_all() -> None:
    other, imported, exported = _facade_ast_parts()
    assert [f"{type(node).__name__} at line {node.lineno}" for node in other] == []
    assert sorted(exported) == sorted(_EXPECTED_OWNERS)
    assert sorted(imported) == sorted([*exported, "ArtifactRef"])
    assert sorted(schemas.__all__) == sorted(_EXPECTED_OWNERS)


def test_schemas_facade_reexports_exact_split_identities() -> None:
    for name, owner_module in _EXPECTED_OWNERS.items():
        facade_obj = getattr(schemas, name)
        split_obj = getattr(owner_module, name)
        assert facade_obj is split_obj, name
        assert getattr(facade_obj, "__module__", "") == owner_module.__name__, name
        if name in robotics_pkg.__all__:
            assert getattr(robotics_pkg, name) is split_obj, name


def test_schemas_internal_modules_form_strict_acyclic_dag() -> None:
    prefix = "alphacore.environments.robotics._schemas."
    modules = {
        path.stem: path for path in sorted(_PRIVATE_DIR.glob("*.py")) if path.stem != "__init__"
    }
    assert set(modules) == {"validation", "actions", "records", "public", "projection"}

    edges: dict[str, set[str]] = {name: set() for name in modules}
    for name, path in modules.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module != "alphacore.environments.robotics.schemas", (
                    f"{name} must not import facade schemas.py"
                )
                if node.module.startswith(prefix):
                    target = node.module.removeprefix(prefix).split(".")[0]
                    edges[name].add(target)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "alphacore.environments.robotics.schemas", (
                        f"{name} must not import facade schemas.py"
                    )
                    if alias.name.startswith(prefix):
                        target = alias.name.removeprefix(prefix).split(".")[0]
                        edges[name].add(target)

    # Kahn topological sort verifies strict acyclicity.
    in_degree = {name: 0 for name in modules}
    for deps in edges.values():
        for dep in deps:
            in_degree[dep] += 1
    queue = [name for name, degree in in_degree.items() if degree == 0]
    visited = 0
    while queue:
        current = queue.pop()
        visited += 1
        for dep in edges[current]:
            in_degree[dep] -= 1
            if in_degree[dep] == 0:
                queue.append(dep)
    assert visited == len(modules), f"cycle detected in _schemas imports: {edges}"


def test_schemas_readme_records_facade_and_internal_modules() -> None:
    readme = _README_PATH.read_text(encoding="utf-8")
    assert "schemas.py" in readme
    for name in ("validation.py", "actions.py", "records.py", "public.py", "projection.py"):
        assert f"_schemas/{name}" in readme


def test_schemas_star_import_and_isinstance_identity_in_fresh_interpreter(tmp_path: Path) -> None:
    script = """
import sys
sys.path.insert(0, sys.argv[1])
import alphacore.environments.robotics.schemas as facade
from alphacore.environments.robotics.schemas import *
from alphacore.environments.robotics._schemas.records import RobotTask as SplitRobotTask
from alphacore.environments.robotics._schemas.public import PublicRobotObservation as SplitPubObs

for name in facade.__all__:
    assert globals()[name] is getattr(facade, name), name

task = RobotTask("t1", "bench", "pick cup", "v1")
assert isinstance(task, SplitRobotTask)
assert isinstance(SplitRobotTask("t2", "bench", "place cup", "v1"), RobotTask)
obs = PublicRobotObservation()
assert isinstance(obs, SplitPubObs)
assert not any(
    mod.startswith(("alphaapollo", "alphadiana", "alphahebe", "mujoco", "torch"))
    for mod in sys.modules
)
"""
    repo_root = str(Path(__file__).resolve().parents[3])
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, repo_root],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr


def test_schemas_split_modules_are_independently_importable() -> None:
    for submodule in ("validation", "actions", "records", "public", "projection"):
        mod = importlib.import_module(f"alphacore.environments.robotics._schemas.{submodule}")
        assert mod.__name__.endswith(f"._schemas.{submodule}")


def test_artifact_ref_compatibility_reexport() -> None:
    from alphacore.artifacts.schemas import ArtifactRef
    from alphacore.environments.robotics.schemas import ArtifactRef as ReexportedArtifactRef

    assert ReexportedArtifactRef is ArtifactRef
