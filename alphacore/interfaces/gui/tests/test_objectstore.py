"""Packaged immutable object receiver, including restart and credential rotation."""

import hashlib

import pytest

pytest.importorskip("fastapi")

from alphacore_gui.object_store_receiver import create_app, main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def test_receiver_immutable_bytes_restart_rotation_and_corruption(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OBJECT_TEST_KEY", "dedicated-test-secret")
    content = b'{"public":"evidence"}'
    digest = hashlib.sha256(content).hexdigest()
    headers = {
        "Authorization": "Bearer dedicated-test-secret",
        "X-Diana-SHA256": digest,
        "If-None-Match": "*",
    }
    app = create_app(tmp_path, credential_ref="OBJECT_TEST_KEY")
    with TestClient(app) as client:
        assert client.head("/objects/workspace/export/page-0.json").status_code == 403
        assert (
            client.put(
                "/objects/workspace/export/page-0.json", content=content, headers=headers
            ).status_code
            == 201
        )
        assert (
            client.put(
                "/objects/workspace/export/page-0.json", content=content, headers=headers
            ).status_code
            == 412
        )
        assert (
            client.head("/objects/workspace/export/page-0.json", headers=headers).headers[
                "X-Diana-SHA256"
            ]
            == digest
        )
        assert (
            client.get("/objects/workspace/export/page-0.json", headers=headers).content == content
        )
        assert client.put("/objects/other", content=b"wrong", headers=headers).status_code == 422
        assert (
            client.put(
                "/objects/other", content=content, headers={**headers, "If-None-Match": "different"}
            ).status_code
            == 422
        )
        monkeypatch.setenv("OBJECT_TEST_KEY", "rotated-test-secret")
        assert (
            client.get("/objects/workspace/export/page-0.json", headers=headers).status_code == 403
        )
    with TestClient(create_app(tmp_path, credential_ref="OBJECT_TEST_KEY")) as client:
        rotated = {"Authorization": "Bearer rotated-test-secret"}
        assert (
            client.get("/objects/workspace/export/page-0.json", headers=rotated).content == content
        )
        (tmp_path / "blobs" / digest[:2] / digest).write_bytes(b"damaged")
        assert (
            client.head("/objects/workspace/export/page-0.json", headers=rotated).status_code == 409
        )
    assert (
        main(["--directory", str(tmp_path), "--credential-ref", "OBJECT_TEST_KEY", "--doctor"]) == 0
    )
    report = capsys.readouterr().out
    assert "http-immutable-v1" in report and "rotated-test-secret" not in report


def test_receiver_rejects_linked_storage_before_writing(tmp_path):
    root, other = tmp_path / "receiver", tmp_path / "other"
    root.mkdir()
    other.mkdir(mode=0o755)
    (root / "blobs").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic"):
        create_app(root)
    assert not list(other.iterdir())
    assert other.stat().st_mode & 0o777 == 0o755
