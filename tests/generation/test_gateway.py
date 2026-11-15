"""Real SDK responses retain Gateway correlation without a second usage owner."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from alphacore.generation.backends.openai_compatible import OpenAICompatibleGenerationBackend
from alphacore.generation.base import GenerationRequest, SamplingOptions
from alphacore.generation.gateway import gateway_response_identity


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("outcome", ["success", "cancel", "error"])
def test_native_request_retains_gateway_headers_and_exact_provider_usage(stream, outcome):
    openai = pytest.importorskip("openai")
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(body)
            self.send_response(503 if outcome == "error" else 200)
            self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
            self.send_header("langfuse-request-id", "gateway-request-1")
            self.send_header("langfuse-trace-id", "a" * 32)
            self.send_header("langfuse-observation-id", "b" * 16)
            self.send_header("x-request-id", "provider-request-1")
            self.send_header("X-Private-Secret", "NOT-AN-IDENTITY")
            self.end_headers()
            if outcome == "error":
                self.wfile.write(
                    b'{"error":{"message":"Controlled local error","type":"server_error"}}'
                )
                return
            common = {"id": "response-1", "model": "fixture", "created": 0}
            usage = {"prompt_tokens": 7, "completion_tokens": 0, "total_tokens": 7}
            if stream:
                for chunk in [
                    {
                        **common,
                        "object": "chat.completion.chunk",
                        "choices": [
                            {"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}
                        ],
                    },
                    {**common, "object": "chat.completion.chunk", "choices": [], "usage": usage},
                ]:
                    self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
                self.wfile.write(b"data: [DONE]\n\n")
            else:
                self.wfile.write(
                    json.dumps(
                        {
                            **common,
                            "object": "chat.completion",
                            "usage": usage,
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {"role": "assistant", "content": "ok"},
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                    ).encode()
                )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def client_factory(**options):
        return openai.OpenAI(http_client=openai.DefaultHttpxClient(trust_env=False), **options)

    events = []
    cancelled = threading.Event()

    class Control:
        def check(self):
            if cancelled.is_set():
                raise InterruptedError("controlled cancellation")

        def remaining_seconds(self):
            return 20

    def observe(event):
        events.append(event)
        if event["kind"] == "gateway_response_received" and outcome == "cancel":
            cancelled.set()

    backend = OpenAICompatibleGenerationBackend(
        base_url=f"http://127.0.0.1:{server.server_port}/v1",
        api_key="fixture-only",
        max_retries=0,
        stream=stream,
        client_factory=client_factory,
        execution_control=Control(),
        event_observer=observe,
    )
    try:
        request = GenerationRequest(
            request_id="native-physical-1",
            model="fixture",
            messages=[{"role": "user", "content": "public"}],
            sampling=SamplingOptions(temperature=0, max_tokens=8),
        )
        if outcome != "success":
            with pytest.raises(InterruptedError if outcome == "cancel" else openai.APIStatusError):
                backend.generate(request)
            assert len(requests) == 1
            identity_events = [e for e in events if e["kind"] == "gateway_response_received"]
            assert len(identity_events) == 1
            assert identity_events[0]["gateway"]["request_id"] == "gateway-request-1"
            return
        result = backend.generate(request)
        assert len(requests) == 1 and result.request_id == "native-physical-1"
        assert result.content == "ok" and result.usage["completion_tokens"] == 0
        assert result.backend_metadata["gateway"] == {
            "request_id": "gateway-request-1",
            "trace_id": "a" * 32,
            "observation_id": "b" * 16,
            "upstream_request_id": "provider-request-1",
        }
        assert "NOT-AN-IDENTITY" not in json.dumps(result.backend_metadata)
        assert not result.is_trainable and result.prompt_token_ids is None
    finally:
        backend.close()
        server.shutdown()
        server.server_close()
        thread.join()


def test_unavailable_or_unsafe_headers_cannot_create_gateway_lineage():
    assert gateway_response_identity({"x-request-id": "ordinary-provider"}) == {}
    assert gateway_response_identity(None) == {}
    assert gateway_response_identity({"langfuse-request-id": "bad\nidentity"}) == {}
    assert gateway_response_identity(
        {
            "langfuse-request-id": "id",
            "langfuse-provider": "a" * 257,
            "Authorization": "private",
            "langfuse-project-id": "project",
        }
    ) == {"request_id": "id", "project_id": "project"}
