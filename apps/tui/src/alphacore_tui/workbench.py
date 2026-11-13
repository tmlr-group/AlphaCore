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


class DashboardError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class Dashboard:
    """Use the same loopback HTTP resources as the browser workbench."""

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

    def _request(self, path: str, body: dict | None = None):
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
                    try:
                        data = json.load(error)
                    except (ValueError, UnicodeError):
                        data = {}
                    data = data if isinstance(data, dict) else {}
                    detail = data.get("error", {})
                    detail = detail if isinstance(detail, dict) else {}
                    if not (
                        self.apollo
                        and error.code == 403
                        and not attempt
                        and detail.get("code") == "session_required"
                    ):
                        message = detail.get("message") or data.get("detail")
                        raise DashboardError(error.code, message or error.reason) from error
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

    def decide(self, task_id, operation_id, decision):
        return self._request(
            f"/api/v1/tasks/{quote(task_id, safe='')}/approval",
            {"id": operation_id, "decision": decision},
        )["task"]

    def runs(self):
        return self._request("/api/runs")

    def run(self, run_id):
        return self._request(f"/api/runs/{quote(run_id, safe='')}")["summary"]

    def jobs(self):
        return self._request("/api/jobs")

    def job(self, job_id):
        return self._request(f"/api/jobs/{quote(job_id, safe='')}")

    def job_logs(self, job_id):
        return self._request(f"/api/jobs/{quote(job_id, safe='')}/logs")["logs"]

    def create_job(self, request):
        return self._request("/api/jobs", request)

    def change_job(self, job_id, action):
        if action not in {"cancel", "resume"}:
            raise ValueError("Unsupported Diana job action.")
        return self._request(f"/api/jobs/{quote(job_id, safe='')}/{action}", {})

    def improvement(self):
        return self._request("/api/v1/improvement")["history"]

    def select_version(self, request):
        return self._request("/api/v1/improvement/select", request)["selection"]


def _apollo_lines(task):
    lines = [f"{task['id']}  {task['status']}", str(task.get("title") or "")]
    lines.extend(f"{event.get('seq', '')}  {event['state']}" for event in task.get("events", []))
    if task.get("failure"):
        lines.append(task["failure"].get("message", "Execution failed"))
    outputs = task.get("evidence", {}).get("outputs") or {}
    lines.extend(task.get("evidence", {}).get("notices", []))
    for operation in task.get("operations", []):
        lines.append(f"{operation['id']}  {operation['state']}")
        if operation["state"] == "pending":
            lines.append(json.dumps(operation["proposal"], ensure_ascii=False, indent=2))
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
    lines.extend(
        f"{row['sequence']}  {row['selection_id']}  {row['status']}  {row['selected_version_id']}"
        for row in history.get("selections", [])
    )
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
    def __init__(self, pages: dict[str, Callable[[], list[str]]], apollo, task_id, actions=None):
        self.pages = pages
        self.actions = actions or {}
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
        value = ""
        while True:
            height, width = screen.getmaxyx()
            available = width - len(label) - 1
            if height < 3 or available < 2:
                raise ValueError("Expand the terminal to enter text.")
            screen.move(height - 1, 0)
            screen.clrtoeol()
            visible = list(_wrap_lines([value], available))[-1] if value else ""
            screen.addstr(label + visible)
            screen.refresh()
            key = screen.get_wch()
            if key in ("\n", "\r", curses.KEY_ENTER):
                return value.strip()
            if key in ("\b", "\x7f", curses.KEY_BACKSPACE):
                value = value[:-1]
            elif isinstance(key, str) and key.isprintable() and len(value) < limit:
                value += key

    def run_action(self, screen, key):
        if key == "o":
            self.task_id = self.input(screen, "Task ID (blank for list): ") or None
        elif key == "n":
            project = self.input(screen, "Project ID: ")
            profile = self.input(screen, "Profile ID: ")
            prompt = self.input(screen, "Prompt: ")
            if not all((project, profile, prompt)):
                return
            key_input = self.input(screen, "Submission key (blank for new): ", 80) or uuid4().hex
            if self.input(screen, "Submit? [y/N] ").lower() == "y":
                try:
                    self.task_id = self.apollo.submit(project, profile, prompt, key_input)["id"]
                except (URLError, OSError, KeyError, ValueError, RuntimeError) as error:
                    raise ValueError(f"Submission {key_input}: {error}") from error
        elif self.task_id:
            if key == "s":
                if self.input(screen, f"Stop {self.task_id}? [y/N] ").lower() == "y":
                    self.apollo.stop(self.task_id)
            else:
                operation = self.input(screen, "Pending operation ID: ")
                decision = {"a": "allow", "d": "deny"}[key]
                task = self.apollo.events(self.task_id, 0)["task"]
                if task["status"] != "running" or not any(
                    row["id"] == operation and row["state"] == "pending"
                    for row in task.get("operations", [])
                ):
                    raise ValueError("Operation is no longer pending. Refresh the task.")
                if self.input(screen, f"{decision.title()} this operation? [y/N] ").lower() == "y":
                    self.apollo.decide(self.task_id, operation, decision)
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
                (
                    "O Open/List  N Submit  S Stop  A Allow  D Deny"
                    if self.page == "Run" and self.apollo
                    else self.actions.get(self.page, ("", {}))[0]
                ),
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
            elif 0 <= key < 128 and (
                (self.page == "Run" and self.apollo and chr(key).lower() in "onsad")
                or chr(key).lower() in self.actions.get(self.page, ("", {}))[1]
            ):
                try:
                    command = chr(key).lower()
                    if self.page == "Run":
                        self.run_action(screen, command)
                    else:
                        self.actions[self.page][1][command](screen)
                        self.offset = 0
                        self.refresh()
                except (
                    curses.error,
                    URLError,
                    OSError,
                    KeyError,
                    ValueError,
                    RuntimeError,
                ) as error:
                    self.offset = 0
                    self.lines = [str(error)]
            elif key == curses.KEY_DOWN:
                self.offset += 1
            elif key == curses.KEY_UP:
                self.offset = max(self.offset - 1, 0)


class EvaluationPage:
    def __init__(self, client, run_id):
        self.client = client
        self.run_id = run_id
        self.job_id = None
        self.logs = False

    def read(self):
        if self.job_id:
            job = self.client.job(self.job_id)
            lines = [
                f"{job['job_id']}  {job['status']}",
                f"Run: {job['run_id']}",
                f"Worker: {job.get('worker_state', 'unknown')}",
                f"Progress: {job.get('progress', 0)}/{job.get('total_tasks', 0)}",
            ]
            if job.get("error"):
                lines.append(job["error"])
            if self.logs:
                lines.extend(["", self.client.job_logs(self.job_id)])
            return lines
        if self.run_id:
            return _evaluation_lines(self.client.run(self.run_id))
        jobs = [f"{row['job_id']}  {row['status']}  {row['run_id']}" for row in self.client.jobs()]
        runs = [f"{row['run_id']}  {row.get('benchmark', '')}" for row in self.client.runs()]
        return ["Jobs", *(jobs or ["No jobs."]), "", "Saved results", *(runs or ["No results."])]

    def open_job(self, screen):
        self.job_id = Workbench.input(screen, "Job ID (blank for list): ") or None
        self.run_id, self.logs = None, False

    def open_result(self, screen):
        self.run_id = Workbench.input(screen, "Run ID (blank for list): ") or None
        self.job_id, self.logs = None, False

    def submit(self, screen):
        path = Workbench.input(screen, "Diana job request JSON file: ")
        if not path:
            return
        request = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        if not isinstance(request, dict):
            raise ValueError("The Diana job request must be a JSON object.")
        if Workbench.input(screen, "Submit this evaluation? [y/N] ").lower() == "y":
            self.job_id = self.client.create_job(request)["job_id"]
            self.run_id, self.logs = None, False

    def change(self, screen, action):
        if not self.job_id:
            raise ValueError("Open a job first.")
        if Workbench.input(screen, f"{action.title()} this job? [y/N] ").lower() == "y":
            receipt = self.client.change_job(self.job_id, action)
            if action == "resume":
                self.job_id = receipt["job_id"]

    def toggle_logs(self, _screen):
        if not self.job_id:
            raise ValueError("Open a job first.")
        self.logs = not self.logs


class ImprovementPage:
    def __init__(self, client, export):
        self.client = client
        self.export = export
        self.history = None
        self.pending = None

    def read(self):
        if self.export:
            self.history = json.loads(self.export.read_text(encoding="utf-8"))
        elif self.client:
            self.history = self.client.improvement()
        else:
            return [
                "Pass --apollo-url for registered Hebe or --improvement-history for a saved export."
            ]
        return _improvement_lines(self.history)

    def select(self, screen):
        if self.history is None:
            raise ValueError("Refresh Improve before selecting a version.")
        version = Workbench.input(screen, "Artifact version ID: ")
        reason = Workbench.input(screen, "Selection reason: ")
        if not version or not reason:
            return
        retry = self.pending and (version, reason) == (
            self.pending["version_id"],
            self.pending["reason"],
        )
        expected = (
            self.pending["expected_version_id"] if retry else self.history["current_version_id"]
        )
        confirmation = (
            "Retry the original selection? [y/N] "
            if retry
            else f"Record selection (current {expected})? [y/N] "
        )
        if Workbench.input(screen, confirmation).lower() != "y":
            return
        if not retry:
            key = Workbench.input(screen, "Request key (blank for new): ", 80) or uuid4().hex
            self.pending = {
                "version_id": version,
                "expected_version_id": expected,
                "reason": reason,
                "idempotency_key": key,
            }
        key = self.pending["idempotency_key"]
        try:
            self.client.select_version(self.pending)
        except DashboardError as error:
            if 400 <= error.status < 500:
                self.pending = None
            raise ValueError(f"Selection request {key}: {error}") from error
        except (OSError, RuntimeError, ValueError) as error:
            raise ValueError(f"Selection request {key}: {error}") from error
        self.pending = None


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

    pages = {"Evaluate": lambda: ["Start alpha-evaluation-dashboard and pass --diana-url."]}
    actions = {}
    if diana:
        evaluate = EvaluationPage(diana, args.evaluation_id)
        pages["Evaluate"] = evaluate.read
        actions["Evaluate"] = (
            "O Job  V Result  N Submit  C Cancel  U Resume  L Logs",
            {
                "o": evaluate.open_job,
                "v": evaluate.open_result,
                "n": evaluate.submit,
                "c": lambda screen: evaluate.change(screen, "cancel"),
                "u": lambda screen: evaluate.change(screen, "resume"),
                "l": evaluate.toggle_logs,
            },
        )
    improve = ImprovementPage(apollo, args.improvement_history)
    pages["Improve"] = improve.read
    if apollo and not args.improvement_history:
        actions["Improve"] = ("S Record artifact selection", {"s": improve.select})
    app = Workbench(pages, apollo, args.task_id, actions)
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
