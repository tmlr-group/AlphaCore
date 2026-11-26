"""The same native operations enforce real identity, scope and workspace isolation."""

import json

import pytest

pytest.importorskip("alphadiana.evaluation_service.api")

from alphacore_gui.evaluation.app import create_app
from fastapi.testclient import TestClient

from alphacore.access import AccessStore


@pytest.fixture
def authenticated(tmp_path):
    identity = AccessStore(tmp_path / "identity")
    alpha, bravo = tmp_path / "alpha", tmp_path / "bravo"
    for workspace, root in (("alpha", alpha), ("bravo", bravo)):
        identity.register_workspace(workspace, workspace, root)
        root.mkdir()
        (root / f"{workspace}.jsonl").write_text(
            json.dumps(
                {
                    "task_id": workspace,
                    "problem": "Public input",
                    "ground_truth": "PRIVATE-" + workspace,
                    "predicted": "wrong",
                    "score": 0,
                    "correct": False,
                    "scorer_name": "exact_match",
                    "scorer_config": {},
                }
            )
            + "\n"
        )
    identity.bootstrap("admin", "correct-admin-password", ["alpha", "bravo"])
    admin_token = identity.login("admin", "correct-admin-password")["token"]
    admin = identity.authenticate(admin_token, "alpha")
    tokens = {"admin": admin_token}
    for role in ("viewer", "reviewer", "editor"):
        invite = identity.invite(admin, username=role, role=role)
        identity.accept_invitation(invite["token"], "correct-user-password")
        tokens[role] = identity.login(role, "correct-user-password")["token"]
    app = create_app(
        results_dir=alpha,
        configs_dir=tmp_path / "configs",
        identity_dir=identity.directory,
        workspace_id="alpha",
        engine_status=lambda: {"ready": True, "release": "fixture-alpha-only"},
        object_targets={
            "archive": {"url": "http://127.0.0.1:9/objects", "credential_ref": "EXPORT_KEY"}
        },
        observation_targets={
            "local-index": {
                "base_url": "http://127.0.0.1:9",
                "project_id": "alpha-project",
                "public_key_ref": "OBS_PUBLIC",
                "secret_key_ref": "OBS_SECRET",
            }
        },
        workspace_policy={
            "providers": {},
            "callouts": {},
            "objects": {"alpha": ["archive"]},
            "observations": {"alpha": ["local-index"]},
        },
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        yield client, identity, tokens


def headers(tokens, role="admin", workspace="alpha"):
    return {"Authorization": "Bearer " + tokens[role], "X-Workspace-Id": workspace}


def operation(client, tokens, name, arguments=None, role="admin", workspace="alpha"):
    return client.post(
        "/api/research/operations/" + name,
        json=arguments or {},
        headers=headers(tokens, role, workspace),
    )


def test_engine_status_is_scoped_read_only_and_cannot_start_services(authenticated):
    client, _, tokens = authenticated
    alpha = operation(client, tokens, "engine.status", role="viewer")
    assert alpha.status_code == 200 and alpha.json()["release"] == "fixture-alpha-only"
    bravo = operation(client, tokens, "engine.status", workspace="bravo")
    assert bravo.status_code == 200 and bravo.json() == {"configured": False, "autostart": False}
    assert operation(client, tokens, "engine.start").status_code == 422
    doctor = operation(client, tokens, "governance.doctor", role="viewer")
    assert doctor.json()["engine"] == alpha.json()


def test_observation_destinations_are_workspace_scoped_and_admin_admitted(authenticated):
    client, _, tokens = authenticated
    alpha = operation(client, tokens, "mirror.destinations", role="viewer")
    assert alpha.status_code == 200 and alpha.json()[0]["project_id"] == "alpha-project"
    assert operation(client, tokens, "mirror.destinations", workspace="bravo").json() == []
    arguments = {
        "source": {"kind": "run", "id": "saved"},
        "destination": "local-index",
        "request_id": "prepare-index",
    }
    for role in ("viewer", "reviewer", "editor"):
        assert operation(client, tokens, "mirror.prepare", arguments, role=role).status_code == 403
    assert operation(
        client, tokens, "mirror.prepare", arguments, workspace="bravo"
    ).status_code in {404, 422}


def test_unauthenticated_and_cross_workspace_reads_fail(authenticated):
    client, identity, tokens = authenticated
    assert client.get("/api/auth/config").json()["profile"] == "multi_user"
    assert client.get("/api/research/cases").status_code == 401
    read = operation(client, tokens, "observe", {"run_id": "alpha"}, role="viewer")
    assert read.status_code == 200 and "PRIVATE-alpha" not in read.text
    assert (
        operation(
            client, tokens, "observe", {"run_id": "bravo"}, role="viewer", workspace="bravo"
        ).status_code
        == 403
    )
    admin_other = operation(client, tokens, "observe", {"run_id": "bravo"}, workspace="bravo")
    assert admin_other.status_code == 200 and admin_other.json()["items"][0]["task_id"] == "bravo"
    assert (
        operation(client, tokens, "observe", {"run_id": "alpha"}, workspace="bravo").status_code
        == 404
    )
    assert client.get("/api/runs/alpha", headers=headers(tokens, "viewer")).status_code == 403
    # Identical row bytes in two workspaces still cannot retarget a qualified link.
    (identity.root_for("bravo") / "alpha.jsonl").write_bytes(
        (identity.root_for("alpha") / "alpha.jsonl").read_bytes()
    )
    source = read.json()["items"][0]["source"]
    assert source["workspace_id"] == "alpha"
    assert (
        operation(client, tokens, "inspect", {"source": source}, workspace="bravo").status_code
        == 403
    )
    people = operation(client, tokens, "people.list", role="viewer")
    assert people.status_code == 200
    assert all(set(person) == {"subject", "username", "role"} for person in people.json())


def test_object_storage_grants_and_revocation_share_native_authority(authenticated):
    client, _, tokens = authenticated
    available = operation(client, tokens, "export.targets")
    assert available.json() == [{"id": "archive", "profile": "http-immutable-v1"}]
    assert "127.0.0.1" not in available.text and "EXPORT_KEY" not in available.text
    assert operation(client, tokens, "export.targets", workspace="bravo").json() == []
    assert operation(client, tokens, "export.schedule_tick", role="editor").status_code == 403
    arguments = {
        "schedule_id": "hourly",
        "expected_version": 0,
        "content": {
            "run_ids": ["alpha"],
            "page_size": 100,
            "interval_seconds": 3600,
            "destination": "archive",
            "enabled": True,
        },
        "request_id": "schedule",
    }
    assert (
        operation(client, tokens, "export.schedule_save", arguments, workspace="bravo").status_code
        == 422
    )
    key = client.post(
        "/api/auth/keys", json={"scopes": ["read", "manage"]}, headers=headers(tokens)
    ).json()
    scoped = {"Authorization": "Bearer " + key["token"], "X-Workspace-Id": "alpha"}
    saved = client.post(
        "/api/research/operations/export.schedule_save", json=arguments, headers=scoped
    )
    assert saved.status_code == 200
    assert operation(client, tokens, "export.scheduler_status").json()["autostart"] is False
    client.post(
        "/api/auth/keys/revoke",
        json={"credential_id": key["credential_id"]},
        headers=headers(tokens),
    ).raise_for_status()
    assert (
        client.post(
            "/api/research/operations/export.schedule_tick", json={}, headers=scoped
        ).status_code
        == 403
    )
    events = operation(client, tokens, "history.list").json()["items"]
    assert any(
        e["credential_id"] == key["credential_id"] and e["operation"] == "save_export_schedule"
        for e in events
    )


def test_native_workflow_requires_same_workspace_source_and_fresh_row(authenticated):
    client, identity, tokens = authenticated
    source = operation(client, tokens, "observe", {"run_id": "alpha"}).json()["items"][0]["source"]
    path = identity.root_for("alpha") / "alpha.jsonl"
    original = path.read_bytes()
    graph = operation(client, tokens, "workflow.graph", {"source": source}, role="viewer")
    assert graph.status_code == 200 and "PRIVATE-alpha" not in graph.text
    assert graph.json()["source"] == source
    assert graph.json()["identity"]["source_sha256"] == source["sha256"]
    assert path.read_bytes() == original
    assert (
        operation(
            client, tokens, "workflow.graph", {"source": source}, workspace="bravo"
        ).status_code
        == 403
    )
    assert (
        client.get("/api/runs/alpha/workflow", headers=headers(tokens, "viewer")).status_code == 403
    )
    path.write_bytes(original.replace(b'"wrong"', b'"changed"'))
    stale = operation(client, tokens, "workflow.graph", {"source": source}, role="viewer")
    assert stale.status_code == 422 and "changed" in stale.json()["detail"]


def test_reviewer_cannot_edit_assets_and_authenticated_attribution_wins(authenticated):
    client, _, tokens = authenticated
    source = operation(client, tokens, "observe", {"run_id": "alpha"}).json()["items"][0]["source"]
    rubric = operation(
        client,
        tokens,
        "put_rubric",
        {
            "request_id": "rubric",
            "definition": {
                "name": "Q",
                "version": "1",
                "dimensions": [
                    {"name": "value", "type": "numeric", "description": "Signed effect"}
                ],
            },
        },
    ).json()
    queue = operation(
        client,
        tokens,
        "create_queue",
        {"name": "Review", "rubric_id": rubric["id"], "sources": [source], "request_id": "queue"},
    ).json()
    review = {
        "reviewer": "forged-admin",
        "authority": "human",
        "values": {"value": {"state": "present", "value": 0}},
        "comment": "",
        "correction": None,
        "anchor": None,
    }
    arguments = {
        "queue_id": queue["id"],
        "position": 0,
        "expected_revision": 0,
        "review": review,
        "complete": True,
        "request_id": "accept",
    }
    assert operation(client, tokens, "save_review", arguments, role="viewer").status_code == 403
    accepted = operation(client, tokens, "save_review", arguments, role="reviewer")
    assert accepted.status_code == 200, accepted.text
    item = client.get(
        f"/api/research/queues/{queue['id']}/items/0", headers=headers(tokens, "viewer")
    ).json()
    assert item["accepted"]["review"]["reviewer"] == "reviewer"
    assert operation(client, tokens, "assets.save", {}, role="reviewer").status_code == 403
    assert (
        client.post(
            "/api/auth/invitations",
            json={"username": "new-user", "role": "admin"},
            headers=headers(tokens, "editor"),
        ).status_code
        == 403
    )


def test_scoped_key_revocation_and_private_projection_denial(authenticated):
    client, _, tokens = authenticated
    key = client.post(
        "/api/auth/keys", json={"scopes": ["read", "manage"]}, headers=headers(tokens)
    ).json()
    scoped = {"Authorization": "Bearer " + key["token"], "X-Workspace-Id": "alpha"}
    assert client.get("/api/research/operations", headers=scoped).status_code == 200
    assert (
        client.post(
            "/api/research/operations/backup.create",
            json={"run_ids": ["alpha"], "request_id": "backup"},
            headers=scoped,
        ).status_code
        == 403
    )
    assert client.get("/api/runs/alpha", headers=scoped).status_code == 403
    assert (
        client.post(
            "/api/research/operations/frozen",
            json={"identity": "missing", "scoring": True},
            headers=scoped,
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/keys/revoke",
            json={"credential_id": key["credential_id"]},
            headers=headers(tokens),
        ).status_code
        == 200
    )
    assert client.get("/api/research/operations", headers=scoped).status_code == 403


def test_local_profile_remains_explicit_and_offline(tmp_path):
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path / "configs")
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/auth/config").json()["profile"] == "local"
        capability = client.get("/api/research/operations").json()
        assert capability["workspace"]["profile"] == "local"
        assert (
            client.post("/api/research/operations/governance.doctor", json={}).json()["offline"]
            is True
        )


def test_workspace_admin_cannot_use_ungranted_server_secrets_or_legacy_host_config(authenticated):
    client, _, tokens = authenticated
    content = {
        "name": "Attempted transport",
        "base_url": "https://ungranted.example/v1",
        "model": "fixture",
        "credential_ref": "OTHER_WORKSPACE_KEY",
        "allowed_models": ["fixture"],
        "capabilities": {"stream": False, "tools": False, "structured_output": False},
    }
    response = operation(
        client,
        tokens,
        "connections.save",
        {
            "connection_id": "outside",
            "expected_version": 0,
            "content": content,
            "request_id": "outside",
        },
    )
    assert response.status_code == 403
    assert operation(client, tokens, "connections.list", {}).json() == []
    assert (
        client.post(
            "/api/jobs",
            headers=headers(tokens),
            json={
                "agent_name": "native",
                "agent_config": {"command": "unadmitted"},
                "benchmark_name": "review_cases",
            },
        ).status_code
        == 403
    )
    assert client.get("/api/runs/alpha", headers=headers(tokens)).status_code == 403


def test_media_payload_and_price_operations_keep_role_and_workspace_boundaries(authenticated):
    import base64

    client, _, tokens = authenticated
    source = operation(client, tokens, "observe", {"run_id": "alpha"}, role="viewer").json()[
        "items"
    ][0]["source"]
    assert (
        operation(client, tokens, "media.list", {"source": source}, role="viewer").status_code
        == 200
    )
    for role in ("viewer", "reviewer"):
        assert (
            operation(
                client,
                tokens,
                "media.upload",
                {
                    "source": source,
                    "name": "supplement",
                    "data_base64": base64.b64encode(b"public").decode(),
                    "request_id": "upload-" + role,
                },
                role=role,
            ).status_code
            == 403
        )
        assert operation(client, tokens, "pricing.save", {}, role=role).status_code == 403
        assert operation(client, tokens, "evaluation.activate", {}, role=role).status_code == 403
    uploaded = operation(
        client,
        tokens,
        "media.upload",
        {
            "source": source,
            "name": "supplement",
            "data_base64": base64.b64encode(b"public").decode(),
            "request_id": "upload",
        },
        role="editor",
    )
    assert uploaded.status_code == 200
    media = operation(client, tokens, "media.list", {"source": source}, role="viewer").json()[
        "items"
    ][0]
    read = operation(
        client, tokens, "media.read", {"source": source, "media_id": media["id"]}, role="viewer"
    )
    assert base64.b64decode(read.json()["data_base64"]) == b"public"
    assert (
        operation(
            client,
            tokens,
            "media.read",
            {"source": source, "media_id": media["id"]},
            workspace="bravo",
        ).status_code
        == 403
    )
    payload = operation(
        client, tokens, "payload.read", {"source": source, "path": ["problem"]}, role="viewer"
    )
    assert (
        payload.status_code == 200
        and base64.b64decode(payload.json()["data_base64"]) == b"Public input"
    )
    assert (
        operation(
            client,
            tokens,
            "payload.read",
            {"source": source, "path": ["ground_truth"]},
            role="viewer",
        ).status_code
        == 422
    )
    assert operation(client, tokens, "pricing.save", {}, role="editor").status_code == 403
