"""Immutable publication checks; no external storage or credentials are used."""

import hashlib

import httpx
import pytest

from alphacore.objectstores import ObjectStoreTargets


def test_unknown_put_reconciles_and_conflicting_bytes_are_never_overwritten(monkeypatch):
    objects, puts = {}, []

    def receive(request):
        assert request.headers["Authorization"] == "Bearer server-secret"
        assert request.url.host == "receiver.invalid"
        if request.method == "HEAD":
            value = objects.get(request.url.path)
            return (
                httpx.Response(404)
                if value is None
                else httpx.Response(
                    200,
                    headers={
                        "X-Diana-SHA256": hashlib.sha256(value).hexdigest(),
                        "Content-Length": str(len(value)),
                    },
                )
            )
        assert request.headers["If-None-Match"] == "*"
        puts.append(request.url.path)
        objects.setdefault(request.url.path, request.content)
        raise httpx.ReadTimeout("fixture dropped the acknowledgement")

    original = httpx.Client

    def client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return original(**kwargs, transport=httpx.MockTransport(receive))

    monkeypatch.setattr(httpx, "Client", client)
    targets = ObjectStoreTargets(
        {"archive": {"url": "https://receiver.invalid/objects", "credential_ref": "EXPORT_SECRET"}},
        resolve_credential=lambda _: "server-secret",
    )
    assert (
        targets.put("archive", key="workspace/export/page-0.json", content=b"public")["status"]
        == "unknown"
    )
    assert targets.put("archive", key="workspace/export/page-0.json", content=b"public")["reused"]
    with pytest.raises(ValueError, match="conflicting"):
        targets.put("archive", key="workspace/export/page-0.json", content=b"changed")
    assert len(puts) == 1
    assert targets.mask({"text": "server-secret"}) == {"text": "<redacted>"}
    assert "SECRET" not in str(targets.available())


@pytest.mark.parametrize(
    "key", ["../object", "/absolute", "a//b", "a/%2e%2e/b", "a?q=1", "a/#b", "a/..", "a/b\\c"]
)
def test_object_keys_cannot_change_destination(key):
    targets = ObjectStoreTargets(
        {"archive": {"url": "http://localhost/objects", "credential_ref": "EXPORT_SECRET"}}
    )
    with pytest.raises(ValueError, match="bounds"):
        targets.put("archive", key=key, content=b"x")


@pytest.mark.parametrize(
    "url",
    [
        "https://user:pass@host/path",
        "https://host/path?key=secret",
        "file:///tmp/file",
        "https://host/path#fragment",
    ],
)
def test_object_destinations_exclude_embedded_credentials(url):
    with pytest.raises(ValueError, match="credential-free"):
        ObjectStoreTargets({"archive": {"url": url, "credential_ref": "EXPORT_SECRET"}})
