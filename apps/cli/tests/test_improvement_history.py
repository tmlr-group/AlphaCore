"""CLI history operations use the canonical repository without running a target."""

import json

import pytest

pytest.importorskip(
    "alphahebe", reason="Actual history integration requires optional Hebe provider"
)

from alphacore_cli.improvement.runs import main as _cli
from alphahebe.artifacts import ArtifactPayload
from alphahebe.runs import RunRepository


def _seed(repository, text, label, parents=()):
    attempt = repository.record_attempt(
        run_id="demo",
        method_id="fixture",
        status="proposed",
        parent_version_ids=parents,
        idempotency_key=f"{label}:attempt",
    )
    return repository.commit_artifact(
        run_id="demo",
        attempt_id=attempt.attempt_id,
        payload=ArtifactPayload(text.encode(), "prompt", "fixture", "text/plain", "1", "text", "1"),
        parent_version_ids=parents,
        idempotency_key=f"{label}:version",
    )


def test_cli_lists_exact_versions_diffs_exports_and_forks(tmp_path, capsys):
    repository = RunRepository(tmp_path / "history")
    repository.create_run("demo", {"fixture": "public-text"})
    baseline = _seed(repository, "baseline", "baseline")
    child = _seed(repository, "changed", "candidate", (baseline.version_id,))
    prefix = [str(repository.root)]
    assert _cli([*prefix, "history", "demo", "--content"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["baseline_version_id"] == baseline.version_id
    assert result["current_version_id"] == baseline.version_id
    assert len(result["versions"]) == 2
    assert _cli([*prefix, "version", child.version_id]) == 0
    assert json.loads(capsys.readouterr().out)["files"]["payload.bin"]["text"] == "changed"
    assert _cli([*prefix, "diff", baseline.version_id, child.version_id]) == 0
    assert json.loads(capsys.readouterr().out)["payload_changed"] is True
    target = tmp_path / "materialized"
    assert _cli([*prefix, "materialize", baseline.version_id, str(target)]) == 0
    capsys.readouterr()
    assert (target / "payload.bin").read_text() == "baseline"
    assert (
        _cli(
            [
                *prefix,
                "fork",
                baseline.version_id,
                "branch",
                "--reason",
                "try another branch",
                "--key",
                "branch-1",
            ]
        )
        == 0
    )
    forked = json.loads(capsys.readouterr().out)
    assert repository.load_payload(forked["version_id"]).content == b"baseline"
    assert repository.list_executions("branch") == ()


def test_cli_restore_records_switch_and_preserves_original(tmp_path, capsys):
    repository = RunRepository(tmp_path / "history")
    repository.create_run("demo", {})
    baseline = _seed(repository, "baseline", "baseline")
    child = _seed(repository, "changed", "candidate", (baseline.version_id,))
    prefix = [str(repository.root)]
    target = tmp_path / "selected"
    assert _cli([*prefix, "materialize", baseline.version_id, str(target)]) == 0
    capsys.readouterr()
    request = [
        *prefix,
        "restore",
        "demo",
        child.version_id,
        str(target),
        "--expected-version",
        baseline.version_id,
        "--reason",
        "operator choice",
        "--key",
        "switch",
    ]
    assert _cli(request) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["status"] == "complete"
    assert repository.current_version("demo") == child.version_id
    assert (target / "payload.bin").read_text() == "changed"
    assert _cli(request) == 0
    assert json.loads(capsys.readouterr().out) == receipt
    assert repository.list_executions("demo") == ()


def test_cli_opens_protected_measurements_with_explicit_token(tmp_path, monkeypatch, capsys):
    if not hasattr(RunRepository, "open_existing_protected"):
        pytest.skip("Requires Hebe with read-only protected history support")
    token = "evaluation-fixture-credential"
    repository = RunRepository(tmp_path / "history", protected_access_token=token)
    repository.create_run("demo", {})
    version = _seed(repository, "baseline", "baseline")
    execution = repository.begin_execution(
        run_id="demo",
        artifact_version_id=version.version_id,
        envelope={"authority": "promotion"},
        idempotency_key="evaluate",
    )
    reference = repository.store_execution_evidence(
        execution.execution_id,
        {"status": "complete", "artifact_digest": version.artifact_digest, "score": 0.75},
    )
    repository.finish_execution(
        execution.execution_id, status="complete", protected_evidence_ref=reference
    )

    prefix = [str(repository.root)]
    assert _cli([*prefix, "measurements", "demo"]) == 0
    public = json.loads(capsys.readouterr().out)
    assert public[0]["evidence_state"] == "protected"
    assert public[0]["score"] is None

    authorized = [*prefix, "--protected-token-env", "TEST_HISTORY_TOKEN", "measurements", "demo"]
    monkeypatch.setenv("TEST_HISTORY_TOKEN", token)
    assert _cli(authorized) == 0
    output = capsys.readouterr().out
    assert token not in output and reference not in output
    measured = json.loads(output)
    assert measured[0]["evidence_state"] == "available"
    assert measured[0]["score"] == 0.75

    monkeypatch.setenv("TEST_HISTORY_TOKEN", "wrong-fixture-token")
    with pytest.raises(SystemExit) as error:
        _cli(authorized)
    assert error.value.code == 2
    output = capsys.readouterr()
    assert "Protected evidence access denied" in output.err
    assert "wrong-fixture-token" not in output.err and not output.out


@pytest.mark.parametrize("empty_file", [False, True])
def test_cli_access_flag_does_not_create_a_ledger(tmp_path, monkeypatch, capsys, empty_file):
    if not hasattr(RunRepository, "open_existing_protected"):
        pytest.skip("Requires Hebe with read-only protected history support")
    missing = tmp_path / "absent"
    database = missing / "run.sqlite3"
    if empty_file:
        missing.mkdir()
        database.touch()
    monkeypatch.setenv("TEST_HISTORY_TOKEN", "fixture-token")
    with pytest.raises(SystemExit) as error:
        _cli([str(missing), "--protected-token-env", "TEST_HISTORY_TOKEN", "measurements", "demo"])
    assert error.value.code == 2
    assert "existing run repository" in capsys.readouterr().err
    if empty_file:
        assert list(missing.iterdir()) == [database]
        assert database.read_bytes() == b""
    else:
        assert not missing.exists()


def test_cli_old_hebe_fails_explicitly_for_protected_access(tmp_path, monkeypatch, capsys):
    if hasattr(RunRepository, "open_existing_protected"):
        monkeypatch.delattr(RunRepository, "open_existing_protected")
    root = tmp_path / "untouched"
    monkeypatch.setenv("TEST_HISTORY_TOKEN", "fixture-token")
    with pytest.raises(SystemExit) as error:
        _cli([str(root), "--protected-token-env", "TEST_HISTORY_TOKEN", "measurements", "demo"])
    assert error.value.code == 2
    assert "requires a Hebe provider with read-only history support" in capsys.readouterr().err
    assert not root.exists()
