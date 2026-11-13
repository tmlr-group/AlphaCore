"""The interaction boundary enforces browser rules before any backend call."""

import json
from http.client import HTTPConnection
from threading import Thread
from types import SimpleNamespace

import pytest
from alphacore_gui.http import WorkbenchServer


class RequestError(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.status = code, status
        super().__init__(message)


@pytest.fixture
def provider():
    calls = []

    def validate(path):
        if path != "/api/v1/tasks":
            raise RequestError("unknown_route", "Unknown mutation.", 404)

    def read(service, path, **kwargs):
        calls.append(("read", service, path, kwargs))
        if path == "/api/v1/attachment":
            return SimpleNamespace(status=200, body=b"Public bytes", mime="text/plain")
        if path != "/api/v1/tasks":
            raise RequestError("unknown_route", "Unknown resource.", 404)
        return SimpleNamespace(
            status=200, body={"api_version": 1, "tasks": []}, mime="application/json"
        )

    def mutate(service, path, body):
        calls.append(("mutate", service, path, body))
        return SimpleNamespace(status=202, body={"created": True}, mime="application/json")

    return SimpleNamespace(
        RequestError=RequestError,
        read_resource=read,
        mutate_resource=mutate,
        validate_mutation_route=validate,
        calls=calls,
    )


@pytest.fixture
def server(provider):
    # An opaque service proves that the GUI cannot inspect backend directories,
    # histories, projections, model policy, or scheduling internals.
    server = WorkbenchServer(object(), provider=provider)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)
    assert not thread.is_alive()


def request(server, path, *, method="GET", body=None, headers=None):
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    defaults = {"Cookie": f"{server.cookie_name}={server.session}"}
    defaults.update(headers or {})
    connection.request(method, path, body=body, headers=defaults)
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result


def mutation_headers(server):
    return {"Origin": server.origin, "X-Alpha-Request": "1", "Content-Type": "application/json"}


def test_optional_improve_uses_the_workbench_session_and_registered_provider(server, provider):
    path = "/api/v1/improvement"
    assert request(server, path)[0] == 404
    calls = []
    server.improvement = SimpleNamespace(
        inspect=lambda: {"run": {"run_id": "registered"}},
        select=lambda body: calls.append(body) or {"selection_id": "selection-1"},
    )
    status, headers, page = request(server, "/improve", headers={"Cookie": ""})
    assert status == 200 and b"improve-select" in page
    assert "HttpOnly; SameSite=Strict" in headers["Set-Cookie"]
    assert request(server, path, headers={"Cookie": ""})[0] == 403
    assert json.loads(request(server, path)[2])["history"]["run"]["run_id"] == "registered"
    kwargs = {"method": "POST", "body": '{"version_id":"version-1"}'}
    assert request(server, path + "/select", **kwargs)[0] == 403
    assert not calls
    status, _, body = request(server, path + "/select", headers=mutation_headers(server), **kwargs)
    assert status == 200 and json.loads(body)["selection"]["selection_id"] == "selection-1"
    assert calls == [{"version_id": "version-1"}] and not provider.calls


def test_public_assets_bootstrap_cookie_and_preserve_browser_headers(server, provider):
    status, headers, body = request(server, "/", headers={"Cookie": ""})
    assert status == 200 and b"Alpha" in body
    assert "HttpOnly; SameSite=Strict" in headers["Set-Cookie"]
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    for path in ("/app.js", "/style.css", "/apollo.png", "/diana.png", "/hebe.png"):
        status, headers, body = request(server, path)
        assert status == 200 and body
        assert "Set-Cookie" not in headers
        if path.endswith(".png"):
            assert body.startswith(b"\x89PNG\r\n\x1a\n")
            assert headers["Content-Type"] == "image/png"
    assert not provider.calls


def test_backend_receives_only_public_resource_parameters(server, provider):
    status, _, body = request(server, "/api/v1/tasks?after=7")
    assert status == 200 and json.loads(body) == {"api_version": 1, "tasks": []}
    assert provider.calls == [
        (
            "read",
            server.service,
            "/api/v1/tasks",
            {
                "query": "after=7",
                "asset_digest": server.asset_digest,
            },
        )
    ]
    status, headers, body = request(server, "/api/v1/attachment")
    assert status == 200 and body == b"Public bytes"
    assert headers["Content-Type"].startswith("text/plain")
    status, _, body = request(
        server,
        "/api/v1/tasks",
        method="POST",
        body='{"task":"public"}',
        headers=mutation_headers(server),
    )
    assert status == 202 and json.loads(body)["created"]
    assert provider.calls[-1] == ("mutate", server.service, "/api/v1/tasks", {"task": "public"})


@pytest.mark.parametrize(
    "changed",
    [
        {"Origin": "null"},
        {"Origin": "https://evil.invalid"},
        {"Origin": "http://127.0.0.1:1"},
        {"Host": "evil.invalid"},
        {"Cookie": ""},
        {"X-Alpha-Request": ""},
        {"Origin": ""},
        {"Sec-Fetch-Site": "cross-site"},
        {"Transfer-Encoding": "chunked"},
    ],
)
def test_rejected_browser_submission_never_calls_backend(server, provider, changed):
    headers = {**mutation_headers(server), **changed}
    status, reply_headers, _ = request(
        server, "/api/v1/tasks", method="POST", body="{}", headers=headers
    )
    assert status in {400, 403}
    assert "Access-Control-Allow-Origin" not in reply_headers
    assert not provider.calls


def test_bad_host_never_creates_session_and_unknown_routes_precede_framing(server, provider):
    status, headers, _ = request(server, "/", headers={"Host": "evil.invalid"})
    assert status == 403 and "Set-Cookie" not in headers
    headers = {"Origin": server.origin, "X-Alpha-Request": "1"}
    status, _, body = request(
        server, "/api/v1/unknown", method="POST", body="invalid", headers=headers
    )
    assert status == 404 and json.loads(body)["error"]["code"] == "unknown_route"
    assert not provider.calls


@pytest.mark.parametrize(
    "headers,body,code",
    [
        ({"Content-Type": "text/plain"}, "{}", 415),
        ({"Content-Length": "0"}, "", 413),
        ({"Content-Length": "32769"}, "", 413),
        ({"Content-Length": "invalid"}, "", 413),
        ({}, "not-json", 400),
    ],
)
def test_invalid_framing_or_json_never_calls_backend(server, provider, headers, body, code):
    status, _, result = request(
        server,
        "/api/v1/tasks",
        method="POST",
        body=body,
        headers={**mutation_headers(server), **headers},
    )
    assert status == code and "error" in json.loads(result)
    assert not provider.calls


def test_duplicate_host_and_options_never_dispatch(server, provider):
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    connection.putrequest("GET", "/")
    connection.putheader("Host", "evil.invalid")
    connection.endheaders()
    response = connection.getresponse()
    assert response.status == 400
    response.read()
    connection.close()
    assert request(server, "/api/v1/tasks", method="OPTIONS")[0] == 405
    assert not provider.calls


def test_sessions_are_bound_to_the_exact_port_and_token(server, provider):
    other = WorkbenchServer(object(), provider=provider)
    try:
        assert other.cookie_name != server.cookie_name
        for cookie in (
            f"alpha_session={server.session}",
            f"{other.cookie_name}={other.session}",
            f"{server.cookie_name}={other.session}",
        ):
            status, _, body = request(server, "/api/v1/tasks", headers={"Cookie": cookie})
            assert status == 403 and json.loads(body)["error"]["code"] == "session_required"
        assert not provider.calls
    finally:
        other.server_close()
