"""Installed Apollo integration: migrate real files without executing a task."""

import pytest

pytest.importorskip("alphaapollo", reason="Workbench migration requires the Apollo provider")
from alphaapollo.workbench import migrate as provider
from alphacore_cli.workbench_migration import main


def test_default_destination_copy_is_verified_and_repeat_is_idempotent(
    tmp_path, monkeypatch, capsys
):
    source = tmp_path / "source"
    source.mkdir()
    (source / "chat.json").write_bytes(b'{"messages":[]}')
    app = tmp_path / "application"
    monkeypatch.setattr(provider, "application_directory", lambda: app)
    main(["--source", str(source)])
    assert "Verified 1 files" in capsys.readouterr().out
    destination = app / "tasks"
    assert (destination / "chat.json").read_bytes() == (source / "chat.json").read_bytes()
    assert (source / provider.MARKER).is_file()
    assert (destination / provider.RECEIPT).is_file()
    assert not (destination / provider.PENDING).exists()
    main(["--source", str(source)])
    assert "Verified 1 files" in capsys.readouterr().out


def test_nested_destination_refuses_without_copying(tmp_path, capsys):
    source = tmp_path / "source"
    source.mkdir()
    (source / "keep.txt").write_text("retained")
    with pytest.raises(SystemExit) as error:
        main(["--source", str(source), "--destination", str(source / "nested")])
    assert error.value.code == 1
    assert "Migration refused" in capsys.readouterr().err
    assert (source / "keep.txt").read_text() == "retained"
    assert not (source / "nested").exists()
