import io
import json
from email.message import Message
from urllib.error import HTTPError

import pytest
from alphacore_tui import workbench


class FakeWorkbenchHTTP:
    """Return the public workbench responses without importing Apollo or GUI."""

    def __init__(self):
        self.session = False
        self.submission = None

    def open(self, request, timeout):
        assert timeout == 5
        if isinstance(request, str):
            assert request == "http://127.0.0.1:8765/"
            self.session = True
            return io.BytesIO(b"<html></html>")
        if not self.session:
            raise HTTPError(
                request.full_url,
                403,
                "Forbidden",
                Message(),
                io.BytesIO(b'{"error":{"code":"session_required"}}'),
            )
        if request.data is not None:
            assert request.get_header("Origin") == "http://127.0.0.1:8765"
            assert request.get_header("X-alpha-request") == "1"
            self.submission = json.loads(request.data)
        data = {
            "api_version": 1,
            "task": {"id": "t-1", "status": "completed", "events": [{"seq": 1, "state": "done"}]},
        }
        return io.BytesIO(json.dumps(data).encode())


def test_submit_and_read_canonical_task_events():
    client = workbench.Dashboard("http://127.0.0.1:8765", apollo=True)
    client.opener = FakeWorkbenchHTTP()
    submitted = client.submit("math", "local", "2 + 3", "attempt-one")
    assert client.opener.submission == {
        "project_id": "math",
        "profile_id": "local",
        "prompt": "2 + 3",
        "idempotency_key": "attempt-one",
    }
    app = workbench.Workbench({}, client, submitted["id"])
    app.refresh()
    assert app.lines == ["t-1  completed", "", "1  done"]


@pytest.mark.parametrize(
    "url", ["https://127.0.0.1:1", "http://example.com:1", "http://127.0.0.1:1/api"]
)
def test_only_explicit_loopback_dashboard_urls(url):
    with pytest.raises(ValueError, match="loopback"):
        workbench.Dashboard(url)


def test_long_results_wrap_and_the_tail_can_be_scrolled_into_view():
    accented = "e\u0301" * 4 + "TAIL"
    app = workbench.Workbench({"Evaluate": lambda: ["中abcdefghiTAIL", accented]}, None, None)
    app.page = "Evaluate"
    visible = {}
    frames = []
    keys = iter([workbench.curses.KEY_DOWN, workbench.curses.KEY_DOWN, ord("q")])

    class Screen:
        def keypad(self, _enabled):
            pass

        def getmaxyx(self):
            return 4, 9

        def erase(self):
            visible.clear()

        def addnstr(self, row, column, text, width):
            self.addstr(row, column, text[:width])

        def addstr(self, row, _column, text):
            visible[row] = text

        def refresh(self):
            frames.append(visible[3])

        def getch(self):
            return next(keys)

    app.display(Screen())
    assert frames == ["中abcdef", "ghiTAIL", accented]


def test_saved_evaluation_and_improvement_do_not_require_backends(tmp_path, monkeypatch):
    history = tmp_path / "history.json"
    history.write_text(
        json.dumps(
            {
                "run": {"run_id": "improve-1"},
                "baseline_version_id": "base",
                "current_version_id": "candidate",
                "versions": [{"version": {"version_id": "candidate"}}],
            }
        )
    )

    def inspect_views(display):
        app = display.__self__
        app.refresh()
        assert "--apollo-url" in app.lines[0]
        app.page = "Evaluate"
        app.refresh()
        assert "--diana-url" in app.lines[0]
        app.page = "Improve"
        app.refresh()
        assert "Selected: candidate" in app.lines

    monkeypatch.setattr(workbench.curses, "wrapper", inspect_views)
    assert workbench.main(["--improvement-history", str(history)]) == 0
