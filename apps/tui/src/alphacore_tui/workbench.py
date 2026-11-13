"""Browse Apollo tasks, Diana evaluations and Hebe improvement history."""

from __future__ import annotations

import argparse
import curses
import json
import sys
import unicodedata
from collections.abc import Callable
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)
from uuid import uuid4


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Dashboard:
    """Read the same loopback HTTP resources as the browser workbench."""

    def __init__(self, origin: str, *, apollo: bool = False):
        url = urlsplit(origin)
        if (
            url.scheme != "http"
            or url.hostname != "127.0.0.1"
            or url.port is None
            or url.netloc != f"127.0.0.1:{url.port}"
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError("Use a loopback dashboard URL such as http://127.0.0.1:8000.")
        self.origin = f"http://{url.netloc}"
        self.apollo = apollo
        self.opener = build_opener(
            ProxyHandler({}), _NoRedirect(), HTTPCookieProcessor(CookieJar())
        )

    def _request(self, path: str, body: dict[str, str] | None = None):
        headers = {}
        payload = None
        if body is not None:
            headers = {
                "Content-Type": "application/json",
                "Origin": self.origin,
                "X-Alpha-Request": "1",
            }
            payload = json.dumps(body).encode()
        for attempt in range(2):
            try:
                request = Request(self.origin + path, data=payload, headers=headers)
                with self.opener.open(request, timeout=5) as response:
                    data = json.load(response)
                break
            except HTTPError as error:
                with error:
                    if not self.apollo or error.code != 403 or attempt:
                        raise
                    data = json.load(error)
                    if data.get("error", {}).get("code") != "session_required":
                        raise
                with self.opener.open(self.origin + "/", timeout=5):
                    pass
        if self.apollo and data.get("api_version") != 1:
            raise ValueError("Apollo workbench API version 1 is required.")
        return data

    def tasks(self):
        return self._request("/api/v1/tasks")["tasks"]

    def events(self, task_id, after):
        query = urlencode({"after": after})
        return self._request(f"/api/v1/tasks/{quote(task_id, safe='')}/events?{query}")

    def submit(self, project_id, profile_id, prompt, key):
        return self._request(
            "/api/v1/tasks",
            {
                "project_id": project_id,
                "profile_id": profile_id,
                "prompt": prompt,
                "idempotency_key": key,
            },
        )["task"]

    def stop(self, task_id):
        return self._request(f"/api/v1/tasks/{quote(task_id, safe='')}/stop", {})["task"]

    def runs(self):
        return self._request("/api/runs")

    def run(self, run_id):
        return self._request(f"/api/runs/{quote(run_id, safe='')}")["summary"]


def _apollo_lines(task):
    lines = [f"{task['id']}  {task['status']}", str(task.get("title") or "")]
    lines.extend(f"{event.get('seq', '')}  {event['state']}" for event in task.get("events", []))
    if task.get("failure"):
        lines.append(task["failure"].get("message", "Execution failed"))
    outputs = task.get("evidence", {}).get("outputs") or {}
    lines.extend(task.get("evidence", {}).get("notices", []))
    if outputs:
        lines += ["", "Output", json.dumps(outputs, ensure_ascii=False, indent=2)]
    return lines


def _evaluation_lines(run):
    lines = [f"{run['run_id']}  {run.get('benchmark', '')}"]
    for key in ("total_tasks", "completed", "failed", "valid_scored", "missing_samples"):
        if key in run:
            lines.append(f"{key.replace('_', ' ')}: {run[key]}")
    for name, value in run.get("evaluation_metrics", {}).items():
        lines.append(f"{name}: {json.dumps(value, ensure_ascii=False)}")
    return lines


def _improvement_lines(history):
    lines = [
        history["run"]["run_id"],
        f"Baseline: {history['baseline_version_id'] or 'unavailable'}",
        f"Selected: {history['current_version_id'] or 'unavailable'}",
        "",
    ]
    lines.extend(row["version"]["version_id"] for row in history["versions"])
    lines.extend(f"{row['outcome']}  {row['reason']}" for row in history.get("promotions", []))
    return lines


def _wrap_lines(lines, width):
    """Keep result text accessible by scrolling, including wide characters."""
    for line in lines:
        for part in str(line).splitlines() or [""]:
            row = []
            columns = 0
            for char in part.expandtabs(4):
                if not char.isprintable():
                    char = "�"
                size = (
                    0
                    if unicodedata.combining(char)
                    else (2 if unicodedata.east_asian_width(char) in {"F", "W"} else 1)
                )
                if row and columns + size > width:
                    yield "".join(row)
                    row = []
                    columns = 0
                row.append(char)
                columns += size
            yield "".join(row)


class Workbench:
    def __init__(self, pages: dict[str, Callable[[], list[str]]], apollo, task_id):
        self.pages = pages
        self.apollo = apollo
        self.task_id = task_id
        self.page = "Run"
        self.offset = 0
        self.lines: list[str] = []

    def refresh(self):
        try:
            self.lines = self.run_page() if self.page == "Run" else self.pages[self.page]()
        except (
            URLError,
            OSError,
            ImportError,
            KeyError,
            TypeError,
            ValueError,
            RuntimeError,
        ) as error:
            self.lines = [f"Unable to load {self.page}: {error}"]

    def run_page(self):
        if self.apollo is None:
            return ["Start alpha-workbench and pass its loopback URL with --apollo-url."]
        if self.task_id:
            return _apollo_lines(self.apollo.events(self.task_id, 0)["task"])
        return [
            f"{task['id']}  {task['status']}  {task.get('title') or ''}"
            for task in self.apollo.tasks()
        ] or ["No Apollo tasks."]

    @staticmethod
    def input(screen, label, limit=4000):
        height, width = screen.getmaxyx()
        if height < 3 or width < len(label) + 3:
            raise ValueError("Expand the terminal to enter text.")
        screen.move(height - 1, 0)
        screen.clrtoeol()
        screen.addstr(label)
        screen.refresh()
        curses.echo()
        try:
            return screen.getstr(limit).decode().strip()
        finally:
            curses.noecho()

    def run_action(self, screen, key):
        if key in (ord("o"), ord("O")):
            self.task_id = self.input(screen, "Task ID (blank for list): ") or None
        elif key in (ord("n"), ord("N")):
            project = self.input(screen, "Project ID: ")
            profile = self.input(screen, "Profile ID: ")
            prompt = self.input(screen, "Prompt: ")
            if not all((project, profile, prompt)):
                return
            key_input = self.input(screen, "Submission key (blank for new): ", 80) or uuid4().hex
            if self.input(screen, "Submit? [y/N] ").lower() == "y":
                try:
                    self.task_id = self.apollo.submit(project, profile, prompt, key_input)["id"]
                except (URLError, OSError, KeyError, ValueError) as error:
                    raise ValueError(f"Submission {key_input}: {error}") from error
        elif self.task_id and self.input(screen, f"Stop {self.task_id}? [y/N] ").lower() == "y":
            self.apollo.stop(self.task_id)
        self.offset = 0
        self.refresh()

    def display(self, screen):
        screen.keypad(True)
        self.refresh()
        while True:
            height, width = screen.getmaxyx()
            screen.erase()
            lines = list(_wrap_lines(self.lines, max(width - 1, 1)))
            viewport = max(height - 3, 0)
            self.offset = min(self.offset, max(len(lines) - viewport, 0))
            visible = [
                f"Alpha  |  {self.page}",
                "1 Run  2 Evaluate  3 Improve  R Refresh  Q Quit",
                "O Open/List  N Submit  S Stop" if self.page == "Run" and self.apollo else "",
                *lines[self.offset : self.offset + viewport],
            ]
            for row, line in enumerate(visible[:height]):
                try:
                    if row < 3:
                        screen.addnstr(row, 0, line, max(width - 1, 0))
                    elif width > 1:
                        screen.addstr(row, 0, line)
                except curses.error:
                    # The terminal can resize between getmaxyx and drawing.
                    pass
            screen.refresh()
            key = screen.getch()
            if key in (ord("q"), ord("Q")):
                return
            if key in (ord("1"), ord("2"), ord("3")):
                self.page = ("Run", "Evaluate", "Improve")[key - ord("1")]
                self.offset = 0
                self.refresh()
            elif key in (ord("r"), ord("R")):
                self.refresh()
            elif self.page == "Run" and self.apollo and key in map(ord, "oOnNsS"):
                try:
                    self.run_action(screen, key)
                except (curses.error, URLError, OSError, KeyError, ValueError) as error:
                    self.offset = 0
                    self.lines = [str(error)]
            elif key == curses.KEY_DOWN:
                self.offset += 1
            elif key == curses.KEY_UP:
                self.offset = max(self.offset - 1, 0)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="alpha-tui", description=__doc__)
    parser.add_argument("--apollo-url", help="Loopback alpha-workbench URL.")
    parser.add_argument("--task-id", help="Inspect an existing Apollo task.")
    parser.add_argument("--diana-url", help="Loopback alpha-evaluation-dashboard URL.")
    parser.add_argument("--evaluation-id", help="Inspect a saved Diana evaluation.")
    parser.add_argument("--improvement-history", type=Path, help="JSON from alpha-runs history.")
    args = parser.parse_args(argv)
    if args.task_id and not args.apollo_url:
        parser.error("--task-id requires --apollo-url")
    if args.evaluation_id and not args.diana_url:
        parser.error("--evaluation-id requires --diana-url")
    try:
        apollo = Dashboard(args.apollo_url, apollo=True) if args.apollo_url else None
        diana = Dashboard(args.diana_url) if args.diana_url else None
    except ValueError as error:
        parser.error(str(error))

    def evaluate_page():
        if diana is None:
            return ["Start alpha-evaluation-dashboard and pass --diana-url."]
        if args.evaluation_id:
            return _evaluation_lines(diana.run(args.evaluation_id))
        return [f"{run['run_id']}  {run.get('benchmark', '')}" for run in diana.runs()] or [
            "No saved evaluations."
        ]

    def improve_page():
        if args.improvement_history is None:
            return ["Pass an alpha-runs history export with --improvement-history."]
        return _improvement_lines(json.loads(args.improvement_history.read_text(encoding="utf-8")))

    app = Workbench({"Evaluate": evaluate_page, "Improve": improve_page}, apollo, args.task_id)
    try:
        curses.wrapper(app.display)
    except KeyboardInterrupt:
        return 130
    except curses.error as error:
        print(f"alpha-tui: a supported terminal is required ({error}).", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
