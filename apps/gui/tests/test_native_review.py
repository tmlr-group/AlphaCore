"""Real HTTP acceptance over Diana's native review state; no provider calls."""

import json

import pytest

pytest.importorskip("alphadiana.evaluation_service.api")

from alphacore_gui.evaluation.app import create_app
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path):
    record = {
        "task_id": "failure",
        "problem": "Return 2",
        "ground_truth": "PRIVATE-SENTINEL",
        "scorer_name": "exact_match",
        "scorer_config": {},
        "predicted": "wrong",
        "score": 0,
        "correct": False,
        "raw_output": "invalid comparison",
        "task_metadata": {"private": "PRIVATE-SENTINEL"},
    }
    (tmp_path / "saved.jsonl").write_text(json.dumps(record) + "\n")
    app = create_app(results_dir=tmp_path, configs_dir=tmp_path / "configs")
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        yield client


def post(client, path, body):
    response = client.post("/api/research/" + path, json=body)
    assert response.status_code == 200, response.text
    assert "PRIVATE-SENTINEL" not in response.text
    return response.json()


def test_inspect_review_freeze_is_one_native_http_flow(client):
    assert client.get("/api/research/capabilities").json()["native_review"] is True
    page = client.get("/api/research/observations?run_id=saved").json()
    source = page["items"][0]["source"]
    inspected = post(client, "inspect", source)
    assert inspected["raw_output"] == "invalid comparison"
    rubric = post(
        client,
        "rubrics",
        {
            "request_id": "rubric",
            "definition": {
                "name": "Quality",
                "version": "1",
                "dimensions": [
                    {"name": "effect", "type": "numeric", "description": "Signed effect"}
                ],
            },
        },
    )
    queue = post(
        client,
        "queues",
        {"request_id": "queue", "name": "Failures", "rubric_id": rubric["id"], "sources": [source]},
    )
    review = {
        "reviewer": "local reviewer",
        "authority": "human",
        "values": {"effect": {"state": "present", "value": -1}},
        "comment": "Check this",
        "correction": "correct comparison",
        "anchor": {"field": "raw_output", "start": 0, "end": 7, "quote": "invalid"},
    }
    submission = {
        "queue_id": queue["id"],
        "position": 0,
        "expected_revision": 0,
        "review": review,
        "complete": True,
        "request_id": "accept",
    }
    accepted = post(client, "reviews", submission)
    assert post(client, "reviews", submission) == accepted
    changed = {**submission, "request_id": "another"}
    assert client.post("/api/research/reviews", json=changed).status_code == 409
    item = client.get(f"/api/research/queues/{queue['id']}/items/0").json()
    assert item["accepted"]["review"]["values"]["effect"]["value"] == -1
    case = post(
        client,
        "cases",
        {
            "name": "Regression",
            "source": source,
            "review_id": accepted["accepted_id"],
            "request_id": "case",
        },
    )
    frozen = post(
        client,
        "freezes",
        {
            "name": "Regression",
            "members": [{"id": case["id"], "version": 1}],
            "request_id": "freeze",
        },
    )
    assert client.get(f"/api/research/freezes/{frozen['id']}").json() == frozen
    assert client.get("/api/research/queues").json()[0]["completed"] == 1
    assert client.get("/api/research/cases").json()[0]["review_id"] == accepted["accepted_id"]
    assert "PRIVATE-SENTINEL" not in json.dumps([item, frozen])


def test_validation_and_cross_origin_protection_apply_to_native_writes(client):
    assert client.post("/api/research/rubrics", json={}).status_code == 422
    assert client.get("/api/research/observations?run_id=../outside").status_code == 422
    assert (
        client.post(
            "/api/research/cases",
            json={"name": "bad"},
            headers={"Origin": "https://foreign.example"},
        ).status_code
        == 403
    )
    assert client.get("/api/research/queues/missing/items/0").status_code == 404


def test_import_failure_is_atomic_over_http(client):
    invalid = json.dumps(
        [
            {
                "name": "valid",
                "problem": "q",
                "ground_truth": "2",
                "scorer_name": "numeric",
                "attachments": {},
            },
            {"name": "broken"},
        ]
    )
    response = client.post(
        "/api/research/imports",
        json={"request_id": "bad-import", "content": invalid, "format": "json"},
    )
    assert response.status_code == 422
    assert client.get("/api/research/cases").json() == []


def test_timeout_after_acceptance_reconciles_to_one_review(client, monkeypatch):
    from alphadiana.review import ReviewWorkspace

    source = client.get("/api/research/observations?run_id=saved").json()["items"][0]["source"]
    rubric = post(
        client,
        "rubrics",
        {
            "request_id": "rubric",
            "definition": {
                "name": "Q",
                "version": "1",
                "dimensions": [{"name": "note", "type": "text", "description": "Note"}],
            },
        },
    )
    queue = post(
        client,
        "queues",
        {"request_id": "queue", "name": "Q", "rubric_id": rubric["id"], "sources": [source]},
    )
    submission = {
        "queue_id": queue["id"],
        "position": 0,
        "expected_revision": 0,
        "review": {
            "reviewer": "local",
            "authority": "human",
            "values": {"note": {"state": "present", "value": ""}},
            "comment": "",
            "correction": None,
            "anchor": None,
        },
        "complete": True,
        "request_id": "accept",
    }
    original = ReviewWorkspace.save_review
    accepted = []

    def interrupted(self, **kwargs):
        accepted.append(original(self, **kwargs))
        raise TimeoutError("response lost after durable acceptance")

    with monkeypatch.context() as patch:
        patch.setattr(ReviewWorkspace, "save_review", interrupted)
        with pytest.raises(TimeoutError):
            client.post("/api/research/reviews", json=submission)
    assert post(client, "reviews", submission) == accepted[0]
    assert client.get("/api/research/queues").json()[0]["completed"] == 1
