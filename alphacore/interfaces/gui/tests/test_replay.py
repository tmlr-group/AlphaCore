"""Replay transport owns presentation; injected providers own recorded data."""

import gzip
import subprocess
import sys
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread

import pytest
from alphacore_gui.replay import ReplaySource, render
from alphacore_gui.replay.app import _Handler
from alphacore_gui.replay.state import Selection


def source(**overrides):
    callbacks = {
        "find_runs": lambda path: [],
        "find_baseline_runs": lambda path: [],
        "build_view": lambda *args, **kwargs: pytest.fail("unexpected BIO read"),
        "build_math_view": lambda path: pytest.fail("unexpected Math read"),
        "build_vla_view": lambda *args: None,
        "resolve_vla_video": lambda *args: pytest.fail("unexpected media read"),
    }
    callbacks.update(overrides)
    return ReplaySource(**callbacks)


def test_empty_pages_need_only_injected_source(tmp_path):
    backend = source()
    assert "Nothing to show" in render(tmp_path, source=backend)
    assert "MATH" in render(tmp_path, "view=math", source=backend)
    assert "VLA" in render(tmp_path, "view=vla", source=backend)


def test_run_selection_cannot_escape_discovered_membership(tmp_path):
    run = tmp_path / "recorded"
    assert Selection.read("run=../../private", [run]).run == run
    assert Selection.read("run=../../private", []).run is None


def test_conflicting_math_inputs_fail(tmp_path):
    with pytest.raises(ValueError, match="not both"):
        render(tmp_path, "view=math", source=source(), math_data=tmp_path, math_runs=())


def test_replay_http_assets_ranges_and_provider_media_boundary(tmp_path):
    video = tmp_path / "episode.mp4"
    video.write_bytes(b"0123456789")
    resolved = []

    def resolve(bundle, case, side):
        resolved.append((bundle, case, side))
        if (case, side) != ("case1", "candidate"):
            raise ValueError("unregistered media")
        return video

    backend = source(resolve_vla_video=resolve)
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        partial(
            _Handler,
            source=backend,
            runs_dir=tmp_path,
            math_data=None,
            math_runs=None,
            vla_bundle=tmp_path,
        ),
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = HTTPConnection(*server.server_address, timeout=5)
    try:
        client.request("GET", "/ui-assets/math_replay.js")
        response = client.getresponse()
        assert response.status == 200
        assert response.getheader("Content-Type").startswith("text/javascript")
        asset = response.read()
        assert len(asset) >= 1024
        for header, expected_encoding in (
            ("br, gzip;q=0", None),
            ("GZIP;Q=0.000", None),
            ("br, gzip;q=0.5", "gzip"),
            ("gzip", "gzip"),
        ):
            client.request("GET", "/ui-assets/math_replay.js", headers={"Accept-Encoding": header})
            response = client.getresponse()
            assert response.status == 200
            assert response.getheader("Content-Encoding") == expected_encoding
            body = response.read()
            assert (gzip.decompress(body) if expected_encoding else body) == asset
        client.request("GET", "/ui-assets/../state.py")
        response = client.getresponse()
        assert response.status == 404
        response.read()
        client.request(
            "GET", "/vla-media/case1/candidate/episode.mp4", headers={"Range": "bytes=2-4"}
        )
        response = client.getresponse()
        assert response.status == 206
        assert response.getheader("Content-Range") == "bytes 2-4/10"
        assert response.read() == b"234"
        assert resolved == [(tmp_path, "case1", "candidate")]
        huge = "9" * 5000
        for header, status, content_range, content in (
            (f"bytes={huge}-", 416, "bytes */10", b""),
            (f"bytes=2-{huge}", 206, "bytes 2-9/10", b"23456789"),
            (f"bytes=-{huge}", 206, "bytes 0-9/10", b"0123456789"),
        ):
            client.request(
                "GET", "/vla-media/case1/candidate/episode.mp4", headers={"Range": header}
            )
            response = client.getresponse()
            assert response.status == status
            assert response.getheader("Content-Range") == content_range
            assert response.read() == content
        client.request("GET", "/vla-media/../private/episode.mp4")
        response = client.getresponse()
        assert response.status == 404
        response.read()
    finally:
        client.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive()


def test_replay_can_render_without_importing_a_backend(tmp_path):
    code = """
import importlib.abc, sys
from pathlib import Path
class Forbid(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'alphaapollo', 'alphadiana', 'alphahebe', 'alphacore'}:
            raise AssertionError('Unexpected backend import: ' + fullname)
sys.meta_path.insert(0, Forbid())
from alphacore_gui.replay import ReplaySource, render
from alphacore_gui.replay.app import UI_ASSETS, STATIC_ROOT
source = ReplaySource(lambda p: [], lambda p: [], lambda *a, **k: {},
                      lambda p: {}, lambda *a: None, lambda *a: None)
assert 'Nothing to show' in render(Path('.'), source=source)
for filename, content_type in UI_ASSETS.values():
    assert (STATIC_ROOT / filename).read_bytes()
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert not list(tmp_path.iterdir())
