import subprocess
import sys
from types import SimpleNamespace

import pytest
from alphacore_gui import _provider_import, providers


def test_help_never_imports_backend_or_foundation(tmp_path):
    code = """
import importlib.abc, runpy, sys
class Forbid(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'alphaapollo', 'alphadiana', 'alphahebe', 'alphacore'}:
            raise AssertionError('Unexpected backend import: ' + fullname)
sys.meta_path.insert(0, Forbid())
sys.argv = ['alpha-workbench', '--help']
runpy.run_module('alphacore_gui', run_name='__main__')
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=10
    )
    assert result.returncode == 0, result.stderr
    assert "--registry" in result.stdout and not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "provider,message",
    [
        (SimpleNamespace(WORKBENCH_API_VERSION=2), "API version 1"),
        (SimpleNamespace(WORKBENCH_API_VERSION=1), "missing TaskService"),
    ],
)
def test_incompatible_service_has_actionable_error(monkeypatch, provider, message):
    monkeypatch.setattr(_provider_import, "import_module", lambda name: provider)
    with pytest.raises(RuntimeError, match=message):
        providers.load_apollo()
