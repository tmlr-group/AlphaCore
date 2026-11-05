"""The improvement UI remains cold until a declared operation is selected."""

import json
import subprocess
import sys
import types

import pytest
from alphacore_cli import _hebe_provider


@pytest.mark.parametrize(
    "name", ["optimize", "replay", "model_evaluation", "pipeline", "runs", "dpo_reference"]
)
def test_help_does_not_import_business_or_training_providers(name):
    script = """
import importlib.abc
import runpy
import sys
class RejectProviders(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = {'alphahebe', 'alphadiana', 'alphaapollo', 'torch', 'ray', 'verl', 'transformers'}
        if fullname.split('.')[0] in blocked:
            raise AssertionError('help imported provider: ' + fullname)
sys.meta_path.insert(0, RejectProviders())
sys.argv = [sys.argv[1], '--help']
runpy.run_module(sys.argv[0], run_name='__main__')
"""
    result = subprocess.run(
        [sys.executable, "-c", script, f"alphacore_cli.improvement.{name}"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout


@pytest.mark.parametrize("historical", [False, True])
def test_reference_command_preserves_defaults_and_exact_explicit_values(monkeypatch, historical):
    from alphacore_cli.improvement import dpo_reference

    captured = {}
    provider = types.ModuleType("alphahebe.integrations.verl.prepare_dpo_reference")
    provider.prepare_reference_cache = lambda **options: captured.update(options)
    provider.IMPROVEMENT_SERVICE_API_VERSION = 1

    def load(name):
        if historical and name == "alphahebe.improvement_service.api":
            raise ModuleNotFoundError("Historical provider", name=name)
        assert name == (provider.__name__ if historical else "alphahebe.improvement_service.api")
        return provider

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    dpo_reference.main(
        [
            "--input",
            "preferences.parquet",
            "--output",
            "cache.parquet",
            "--model",
            "model",
            "--batch-size",
            "2",
            "--max-length",
            "99",
            "--apply-chat-template-kwargs",
            '{"enable_thinking":false}',
            "--device",
            "cpu",
        ]
    )
    assert captured == {
        "input_path": "preferences.parquet",
        "output_path": "cache.parquet",
        "model_path": "model",
        "revision": None,
        "batch_size": 2,
        "max_length": 99,
        "truncation": "error",
        "prompt_key": "prompt",
        "chosen_key": "chosen",
        "rejected_key": "rejected",
        "apply_chat_template_kwargs": {"enable_thinking": False},
        "trust_remote_code": False,
        "device": "cpu",
    }
    defaults = dpo_reference.parse_args(["--input", "in", "--output", "out", "--model", "model"])
    assert (defaults.batch_size, defaults.max_length, defaults.device) == (4, 2048, None)


@pytest.mark.parametrize("value", ["[]", "null", "not json"])
def test_reference_command_rejects_non_object_template_options(value):
    from alphacore_cli.improvement.dpo_reference import parse_args

    with pytest.raises(SystemExit) as error:
        parse_args(
            [
                "--input",
                "in",
                "--output",
                "out",
                "--model",
                "model",
                "--apply-chat-template-kwargs",
                value,
            ]
        )
    assert error.value.code == 2


@pytest.mark.parametrize("historical", [False, True])
def test_optimize_command_passes_recipe_location_and_resume_to_domain(
    tmp_path, monkeypatch, capsys, historical
):
    from alphacore_cli.improvement import optimize

    captured = {}
    provider = types.ModuleType("alphahebe.integrations.diana.optimize")

    def run_file(config_path, output, *, resume):
        captured.update(config_path=config_path, output=output, resume=resume)
        return {"run_id": "fixture"}

    provider.run_file = run_file
    provider.optimize_diana_file = run_file
    provider.IMPROVEMENT_SERVICE_API_VERSION = 1

    def load(name):
        if historical and name == "alphahebe.improvement_service.api":
            raise ModuleNotFoundError("Historical provider", name=name)
        assert name == (provider.__name__ if historical else "alphahebe.improvement_service.api")
        return provider

    monkeypatch.setattr(_hebe_provider, "import_module", load)
    recipe, output = tmp_path / "recipe.json", tmp_path / "results"
    optimize.main([str(recipe), "--output", str(output), "--resume"])
    assert captured == {"config_path": recipe, "output": output, "resume": True}
    assert json.loads(capsys.readouterr().out) == {"run_id": "fixture"}
