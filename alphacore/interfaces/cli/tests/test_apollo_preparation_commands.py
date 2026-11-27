"""These command parsers can describe and reject input without business imports."""

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "name",
    [
        "math_preparation",
        "workbench_migration",
        "workflow",
        "robotics",
        "robotics_report",
        "workflow_optimization",
        "optimization",
        "trajectory_viewer",
        "external_smoke",
    ],
)
def test_preparation_help_does_not_import_business_packages(name):
    code = """
import importlib.abc
import runpy
import sys
class RejectBusiness(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'alphaapollo', 'alphadiana', 'alphahebe'}:
            raise AssertionError(fullname)
sys.meta_path.insert(0, RejectBusiness())
sys.argv = [sys.argv[1], '--help']
runpy.run_module(sys.argv[0], run_name='__main__')
"""
    result = subprocess.run(
        [sys.executable, "-c", code, f"alphacore_cli.{name}"], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout


def test_math_preparation_requires_output_before_provider_import(tmp_path, monkeypatch):
    from alphacore_cli.math_preparation import main

    monkeypatch.setitem(sys.modules, "alphaapollo.workflows.prepare_math", None)
    with pytest.raises(SystemExit) as error:
        main(["--config", str(tmp_path / "absent.yaml")])
    assert error.value.code == 2
    assert list(tmp_path.iterdir()) == []
