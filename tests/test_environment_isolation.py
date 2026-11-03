import subprocess
import sys

import pytest

from alphacore.environments.robotics.sources import VERSIONS, source


def test_environment_contracts_do_not_import_business_packages_or_simulators():
    code = """
import importlib.abc, sys
blocked = {'alphaapollo', 'alphadiana', 'alphahebe', 'torch', 'mujoco', 'isaacsim'}
class Forbid(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in blocked:
            raise AssertionError(fullname)
sys.meta_path.insert(0, Forbid())
from alphacore.environments.robotics import RobotTask, RobotProtocolError
from alphacore.environments.bio.state_model import StateModelBinding
from alphacore.environments.bio.state_receipts import StateInferenceReceipt
assert not blocked.intersection(sys.modules)
"""
    subprocess.run([sys.executable, "-I", "-c", code], check=True, capture_output=True, text=True)


def test_source_roots_preserve_explicit_consumer_and_legacy_configuration(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHACORE_ROBOTICS_SOURCES", raising=False)
    monkeypatch.delenv("ALPHAAPOLLO_ROBOTICS_SOURCES", raising=False)
    name = next(iter(VERSIONS))
    assert source(name, default_root=tmp_path) == tmp_path / name
    monkeypatch.setenv("ALPHAAPOLLO_ROBOTICS_SOURCES", str(tmp_path / "legacy"))
    assert source(name, default_root=tmp_path) == tmp_path / "legacy" / name
    monkeypatch.setenv("ALPHACORE_ROBOTICS_SOURCES", str(tmp_path / "shared"))
    assert source(name) == tmp_path / "shared" / name
    monkeypatch.setenv("ALPHACORE_ROBOTICS_SOURCES", "relative")
    with pytest.raises(ValueError, match="absolute"):
        source(name)
