"""A relocated serving owner cannot hide a broken installation behind a facade."""

import argparse
from types import SimpleNamespace

import pytest
from alphacore_cli import _serving


@pytest.mark.parametrize("missing", ["alphaapollo.domains", "alphaapollo.domains.bio.mcp"])
def test_missing_canonical_owner_loads_exact_legacy(monkeypatch, missing):
    calls = []
    expected = SimpleNamespace(SERVING_API_VERSION=1)

    def load(name):
        calls.append(name)
        if len(calls) == 1:
            raise ModuleNotFoundError(name=missing)
        return expected

    monkeypatch.setattr(_serving.importlib, "import_module", load)
    assert (
        _serving.provider(
            argparse.ArgumentParser(), "alphaapollo.domains.bio.mcp", legacy="old.mcp"
        )
        is expected
    )
    assert calls == ["alphaapollo.domains.bio.mcp", "old.mcp"]


@pytest.mark.parametrize("problem", ["dependency", "import", "version"])
def test_broken_canonical_owner_never_falls_back(monkeypatch, problem):
    calls = []

    def load(name):
        calls.append(name)
        if problem == "dependency":
            raise ModuleNotFoundError(name="rdkit")
        if problem == "import":
            raise ImportError("broken canonical import")
        return SimpleNamespace(SERVING_API_VERSION=2)

    monkeypatch.setattr(_serving.importlib, "import_module", load)
    with pytest.raises(SystemExit) as failure:
        _serving.provider(
            argparse.ArgumentParser(), "alphaapollo.domains.bio.mcp", legacy="old.mcp"
        )
    assert failure.value.code == 2
    assert calls == ["alphaapollo.domains.bio.mcp"]


def test_existing_canonical_owner_does_not_import_legacy(monkeypatch):
    calls = []
    expected = SimpleNamespace(SERVING_API_VERSION=1)
    monkeypatch.setattr(
        _serving.importlib, "import_module", lambda name: calls.append(name) or expected
    )
    assert (
        _serving.provider(argparse.ArgumentParser(), "canonical.mcp", legacy="old.mcp") is expected
    )
    assert calls == ["canonical.mcp"]
