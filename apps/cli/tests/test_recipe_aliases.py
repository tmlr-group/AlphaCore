"""Legacy recipe aliases preserve caller-owned paths and arbitrary overrides."""

import sys

import pytest
from alphacore_cli._hydra_compat import bundled_recipe_aliases, recipe_arguments


@pytest.mark.parametrize("flag", ["--config-name", "-cn"])
@pytest.mark.parametrize("equal", [False, True])
@pytest.mark.parametrize("suffix", ["", ".yaml"])
def test_legacy_name_forms_preserve_order_and_other_overrides(flag, equal, suffix):
    name = "old" + suffix
    option = [flag + "=" + name] if equal else [flag, name]
    replacement = [flag + "=new" + suffix] if equal else [flag, "new" + suffix]
    tail = ["trainer.max_steps=2", "+metadata.note=old", "--cfg", "job"]
    assert recipe_arguments([*option, *tail], {"old": "new"}) == [*replacement, *tail]


@pytest.mark.parametrize("flag", ["--config-path", "-cp", "--config-dir", "-cd"])
@pytest.mark.parametrize("equal", [False, True])
def test_explicit_recipe_search_path_keeps_custom_names(flag, equal):
    custom = [flag + "=/explicit"] if equal else [flag, "/explicit"]
    arguments = ["--config-name=old", *custom]
    assert recipe_arguments(arguments, {"old": "new"}) == arguments


def test_alias_context_restores_argv_identity_after_error(monkeypatch):
    original = ["command", "--config-name=old"]
    monkeypatch.setattr(sys, "argv", original)
    with pytest.raises(RuntimeError):
        with bundled_recipe_aliases({"old": "new"}):
            assert sys.argv == ["command", "--config-name=new"]
            raise RuntimeError("provider unavailable")
    assert sys.argv is original
