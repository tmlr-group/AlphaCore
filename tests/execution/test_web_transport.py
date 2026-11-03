"""Public HTTP transport provider parity without an application import."""

import json
import socket
import subprocess
import sys

import pytest

from alphacore.execution.tools.web import _http


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://u:p@example.org/",
        "ftp://example.org/",
        "http://example.org:22/",
        "https://example.org/\r\nInjected:yes",
    ],
)
def test_invalid_urls(url):
    with pytest.raises(ValueError):
        _http.checked_url(url)


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1"]
)
def test_public_dns_validation(address, monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 80))],
    )
    with pytest.raises(ValueError, match="non_public"):
        _http._public_addresses("host.example", 80)


def test_worker_rejects_private_address_without_network():
    result = subprocess.run(
        [sys.executable, "-I", _http.__file__],
        input=json.dumps({"url": "http://127.0.0.1/"}),
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["error"] == "non_public_address"


def test_transport_pins_address_and_rechecks_redirect(monkeypatch):
    """A public page redirect cannot connect to a private destination."""
    addresses, connections = [], []

    def resolve(host, port, **kwargs):
        addresses.append(host)
        ip = "93.184.216.34" if host == "example.org" else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    class Sock:
        def __init__(self, *args):
            pass

        def settimeout(self, value):
            pass

        def connect(self, address):
            connections.append(address)

        def close(self):
            pass

    class Response:
        status = 302

        def getheader(self, name, default=None):
            return "http://internal.example/" if name == "Location" else default

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "socket", Sock)
    monkeypatch.setattr(_http.http.client, "HTTPConnection", Connection)
    with pytest.raises(ValueError, match="non_public_address"):
        _http.request_bytes({"url": "http://example.org/"})
    assert addresses == ["example.org", "internal.example"]
    assert connections == [("93.184.216.34", 80)]
    with pytest.raises(ValueError, match="redirect_rejected"):
        _http.request_bytes(
            {"url": "http://example.org/", "body": {}, "headers": {"Authorization": "secret"}}
        )


def test_transport_rejects_oversize_body_and_closes(monkeypatch):
    closed = []

    class Sock:
        def __init__(self, *args):
            pass

        def settimeout(self, value):
            pass

        def connect(self, address):
            pass

        def close(self):
            closed.append("socket")

    class Response:
        status = 200

        def getheader(self, name, default=None):
            return default

        def read(self, count):
            assert count == _http.MAX_BYTES + 1
            return b"a" * count

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            closed.append("connection")

    monkeypatch.setattr(
        _http,
        "_public_addresses",
        lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))],
    )
    monkeypatch.setattr(socket, "socket", Sock)
    monkeypatch.setattr(_http.http.client, "HTTPConnection", Connection)
    with pytest.raises(ValueError, match="response_too_large"):
        _http.request_bytes({"url": "http://example.org/"})
    assert closed == ["connection", "socket"]


@pytest.mark.parametrize("tls", [False, True])
def test_connection_falls_back_across_validated_addresses_and_keeps_tls_host(monkeypatch, tls):
    addresses = [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700:4700::1111", 443, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443)),
    ]
    sockets, attempted, tls_hosts = [], [], []

    class Sock:
        def __init__(self, family, *args):
            self.family, self.closed, self.timeouts = family, False, []
            sockets.append(self)

        def settimeout(self, timeout):
            self.timeouts.append(timeout)

        def connect(self, address):
            attempted.append(address)
            if self.family == socket.AF_INET6:
                raise OSError("Network unreachable")

        def close(self):
            self.closed = True

    class TLSContext:
        def wrap_socket(self, sock, *, server_hostname):
            tls_hosts.append(server_hostname)
            return sock

    monkeypatch.setattr(_http, "_public_addresses", lambda host, port: addresses)
    monkeypatch.setattr(_http.time, "monotonic", lambda: 0)
    monkeypatch.setattr(socket, "socket", Sock)
    monkeypatch.setattr(_http.ssl, "create_default_context", TLSContext)
    result = _http._connect_public("source.example", 443, tls=tls, deadline=20)

    assert attempted == [address[4] for address in addresses]
    assert sockets[0].closed
    assert not result.closed
    assert result is sockets[1]
    assert sockets[0].timeouts == [10]
    assert tls_hosts == (["source.example"] if tls else [])
    result.close()


def test_connection_fallback_reserves_time_and_closes_every_failed_socket(monkeypatch):
    now = [0.0]
    attempts, closed = [], []
    addresses = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 80))
        for address in ("1.1.1.1", "8.8.8.8", "9.9.9.9")
    ]

    class Sock:
        def __init__(self, *args):
            self.timeout = None

        def settimeout(self, timeout):
            self.timeout = timeout

        def connect(self, address):
            attempts.append((address, self.timeout))
            now[0] += self.timeout
            raise TimeoutError("connection timed out")

        def close(self):
            closed.append(self)

    monkeypatch.setattr(_http, "_public_addresses", lambda *args: addresses)
    monkeypatch.setattr(_http.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(socket, "socket", Sock)
    with pytest.raises(TimeoutError):
        _http._connect_public("source.example", 80, tls=False, deadline=9)
    assert [address for address, _ in attempts] == [address[4] for address in addresses]
    assert [timeout for _, timeout in attempts] == [3, 3, 3]
    assert now[0] == 9
    assert len(closed) == 3


def test_expired_connection_deadline_does_not_create_a_socket(monkeypatch):
    monkeypatch.setattr(_http.time, "monotonic", lambda: 1)
    monkeypatch.setattr(
        _http,
        "_public_addresses",
        lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 80))],
    )
    monkeypatch.setattr(socket, "socket", lambda *args: pytest.fail("deadline expired"))
    with pytest.raises(TimeoutError):
        _http._connect_public("source.example", 80, tls=False, deadline=1)


@pytest.mark.parametrize("timeout", [True, 0, -1, float("nan"), float("inf"), "30"])
def test_worker_rejects_invalid_system_timeouts_before_network(timeout):
    with pytest.raises(ValueError, match="invalid_timeout"):
        _http.request_bytes({"url": "https://example.org", "timeout_s": timeout})


def test_dns_answers_are_all_validated_before_any_connection(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 80)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80)),
        ],
    )
    monkeypatch.setattr(socket, "socket", lambda *args: pytest.fail("unsafe DNS answer"))
    with pytest.raises(ValueError, match="non_public_address"):
        _http._connect_public("source.example", 80, tls=False, deadline=10)
