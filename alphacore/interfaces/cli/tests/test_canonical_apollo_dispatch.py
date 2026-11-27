"""Exercise command dispatch against actual canonical Apollo provider modules."""

import importlib
import json

import pytest

pytest.importorskip("alphaapollo", reason="Actual dispatch requires optional Apollo provider")


def test_optimization_dispatch_preserves_paths_and_serializes_result(tmp_path, monkeypatch, capsys):
    from alphacore_cli.workflow_optimization import main

    provider = importlib.import_module("alphaapollo.integrations.hebe.main")
    config = tmp_path / "configuration.yaml"
    output = tmp_path / "output"
    calls = []

    def run(config_path, *, output_directory):
        calls.append((config_path, output_directory))
        return {"status": "completed", "score": 0.75}

    monkeypatch.setattr(provider, "run_configured_optimization", run)
    assert main([str(config), "--output-directory", str(output)]) == 0
    assert calls == [(config, output)]
    assert json.loads(capsys.readouterr().out) == {"status": "completed", "score": 0.75}


def test_optimization_reports_actual_provider_environment_error(tmp_path, monkeypatch, capsys):
    from alphacore_cli.workflow_optimization import main

    provider = importlib.import_module("alphaapollo.integrations.hebe.main")

    def fail(*args, **kwargs):
        raise provider.OptimizationEnvironmentError("missing approved optimization configuration")

    monkeypatch.setattr(provider, "run_configured_optimization", fail)
    with pytest.raises(SystemExit) as error:
        main([str(tmp_path / "configuration.yaml")])
    assert error.value.code == 2
    assert "missing approved optimization configuration" in capsys.readouterr().err


def test_external_smoke_dispatch_preserves_limits_and_agent_failure(tmp_path, monkeypatch, capsys):
    from alphacore_cli.external_smoke import main

    provider = importlib.import_module("alphaapollo.reasoning.agents.external.smoke")
    calls = []

    def run(selected, **kwargs):
        calls.append((selected, kwargs))
        return [{"agent": "codex", "status": "missing_cli", "detail": "unavailable"}]

    monkeypatch.setattr(provider, "run_comparison", run)
    assert (
        main(["--agents", " codex, pi ", "--timeout", "12", "--bridged", "--out", str(tmp_path)])
        == 1
    )
    assert calls == [
        (["codex", "pi"], {"timeout_s": 12.0, "out": tmp_path, "bridged": True, "progress": print})
    ]
    text = capsys.readouterr().out
    assert "unavailable" in text
    assert "1 of 1 agent(s)" in text
    assert provider.EXPECTED_ANSWER in text


def test_external_smoke_reports_actual_provider_unknown_agent(monkeypatch, capsys):
    from alphacore_cli.external_smoke import main

    provider = importlib.import_module("alphaapollo.reasoning.agents.external.smoke")

    def fail(*args, **kwargs):
        raise provider.UnknownAgentError("unknown agent: deliberately-invalid")

    monkeypatch.setattr(provider, "run_comparison", fail)
    assert main(["--agents", "deliberately-invalid"]) == 2
    assert "unknown agent: deliberately-invalid" in capsys.readouterr().err
