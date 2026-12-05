"""Byte limits are checked before unlinking or binding configured sockets."""

import pytest
from alphacore_serving import unixsocket
from alphacore_serving.service import _handoff_socket, _take_listener
from alphacore_serving.useractions import ActionSettings


@pytest.mark.parametrize("platform,limit", [("darwin", 103), ("linux", 107)])
def test_unix_path_limit_counts_encoded_bytes(monkeypatch, platform, limit):
    monkeypatch.setattr(unixsocket.sys, "platform", platform)
    unixsocket.validate_socket_path("x" * limit)
    with pytest.raises(ValueError, match="shorter private directory"):
        unixsocket.validate_socket_path("x" * (limit + 1))
    with pytest.raises(ValueError):
        unixsocket.validate_socket_path("é" * (limit // 2 + 1))


def test_configured_socket_rejected_before_filesystem_changes(tmp_path):
    path = tmp_path / ("x" * 108)
    path.write_text("preserve")
    with pytest.raises(ValueError, match="Unix socket path"):
        ActionSettings(str(path), ("unused",))
    with pytest.raises(ValueError, match="Unix socket path"):
        _handoff_socket(path)
    with pytest.raises(ValueError, match="Unix socket path"):
        _take_listener(path, "127.0.0.1", 0)
    assert path.read_text() == "preserve"
