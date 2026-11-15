"""One-shot OTLP acknowledgements and bounded observations-first recovery reads."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from alphacore.observability import ObservationTarget, envelope, observation


def body():
    return envelope(
        [
            observation(
                trace_id="1" * 32,
                span_id="2" * 16,
                name="Fixture",
                start_ns=1000,
                end_ns=2000,
                attributes={"fixture": True},
            )
        ]
    )


@pytest.fixture
def receiver():
    state = {"requests": [], "status": 200, "response": {}, "delay": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            state["requests"].append(
                {
                    "path": self.path,
                    "headers": dict(self.headers),
                    "body": json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                }
            )
            time.sleep(state["delay"])
            try:
                self.send_response(state["status"])
                self.send_header("Location", "/unexpected-redirect")
                self.end_headers()
                self.wfile.write(json.dumps(state["response"]).encode())
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            state["requests"].append({"path": self.path})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"data": [], "meta": {"cursor": "next-page"}}).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    target = ObservationTarget(
        f"http://127.0.0.1:{server.server_port}",
        public_key_ref="FIXTURE_PUBLIC",
        secret_key_ref="FIXTURE_SECRET",
        project_id="fixture-project",
        resolve_credential=lambda name: "private-fixture-" + name,
        timeout=0.1,
    )
    yield target, state
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.parametrize(
    "status,response,expected",
    [
        (200, {}, "accepted"),
        (200, {"partialSuccess": {"rejectedSpans": "1"}}, "partial"),
        (200, {"partialSuccess": {"rejectedSpans": False}}, "unknown"),
        (503, {}, "unknown"),
        (302, {}, "unknown"),
        (403, {}, "rejected"),
    ],
)
def test_acknowledgement_is_not_visibility_and_never_retries(receiver, status, response, expected):
    target, state = receiver
    state.update(status=status, response=response)
    result = target.publish(body())
    assert result["state"] == expected
    assert len(state["requests"]) == 1
    assert state["requests"][0]["headers"]["x-langfuse-ingestion-version"] == "4"
    assert "private-fixture" not in json.dumps([result, target.public_identity()])


def test_timeout_after_request_is_unknown_with_no_second_post(receiver):
    target, state = receiver
    state["delay"] = 0.2
    assert target.publish(body())["state"] == "unknown"
    assert len(state["requests"]) == 1


def test_empty_page_cursor_is_preserved_and_queries_require_time_bounds(receiver):
    target, state = receiver
    page = target.observations(
        from_time="2026-11-13T00:00:00Z", to_time="2026-11-14T00:00:00Z", trace_id="1" * 32
    )
    assert page == {"state": "visible_page", "items": [], "cursor": "next-page"}
    assert "/v2/observations?" in state["requests"][0]["path"]
    with pytest.raises(ValueError, match="window"):
        target.observations(
            from_time="2026-11-13T00:00:00", to_time="2026-11-14T00:00:00", trace_id="1" * 32
        )
    assert len(state["requests"]) == 1


def test_batch_size_and_reserved_keys_fail_before_dispatch(receiver):
    _, state = receiver
    row = body()["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    with pytest.raises(ValueError, match="1–100"):
        envelope([row] * 101)
    with pytest.raises(ValueError, match="repeats"):
        envelope([row, row])
    with pytest.raises(ValueError, match="Unsafe"):
        observation(
            trace_id="1" * 32,
            span_id="2" * 16,
            name="Untrusted",
            start_ns=1,
            end_ns=2,
            attributes={"langfuse.metadata.__proto__.secret": "untrusted"},
        )
    assert state["requests"] == []
