"""Browser acceptance for installed native assets and scoped workspace clients.

Uses constructed saved evidence and one scripted local HTTP/SSE trial. GUI
actions prepare/cancel work; no real provider or external notification is used.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def main():
    import uvicorn
    from alphacore_gui.evaluation.app import create_app
    from alphacore_gui.object_store_receiver import create_app as create_object_app
    from alphadiana.benchmarks.base import BenchmarkTask
    from alphadiana.harness.base import AgentResponse
    from alphadiana.research.service import ResearchService
    from alphadiana.results.store import ResultStore
    from alphadiana.scorer.base import ScoreResult
    from playwright.sync_api import expect, sync_playwright

    from alphacore.security.accounts_and_permissions import AccessStore

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args()
    if args.installed:
        import alphacore_gui.evaluation
        import alphadiana

        import alphacore

        assert sys.prefix != sys.base_prefix
        assert shutil.which("node") is None
        for module in (alphacore, alphacore_gui.evaluation, alphadiana):
            assert Path(module.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()), (
                module.__file__
            )
    args.output.mkdir(parents=True, exist_ok=False)
    root, other = args.output / "alpha", args.output / "beta"
    store = ResultStore(
        str(root), "saved", run_metadata={"scorer_name": "exact_match", "scorer_config": {}}
    )
    store.append(
        BenchmarkTask("recorded-failure", "Public input", "PRIVATE-REFERENCE-SENTINEL"),
        AgentResponse(
            answer="wrong",
            raw_output="An invalid comparison",
            request_messages=[{"role": "user", "content": "Public input"}],
            metadata={"execution_started_at": "2026-11-13T00:00:00Z"},
        ),
        ScoreResult(False, 0, "PRIVATE-REFERENCE-SENTINEL", "wrong"),
    )
    original = (root / "saved.jsonl").read_bytes()
    index_store = ResultStore(str(root), "live-index")
    for i in range(205):
        index_store.append(
            BenchmarkTask(f"index-{i:04d}", "Public index input", "PRIVATE-REFERENCE-SENTINEL"),
            AgentResponse(answer="wrong", raw_output="Constructed index observation"),
            ScoreResult(False, 0, "PRIVATE-REFERENCE-SENTINEL", "wrong"),
        )
    long_runs = ["browser-layout-comparison__opencode-" + str(i) * 60 for i in (1, 2)]
    for run_id in long_runs:
        layout_store = ResultStore(
            str(root), run_id, run_metadata={"scorer_name": "exact_match", "scorer_config": {}}
        )
        layout_store.append(
            BenchmarkTask("layout", "Constructed public input", "Output"),
            AgentResponse(answer="Output", raw_output="Output"),
            ScoreResult(True, 1, "Output", "Output"),
        )
        layout_store.save_manifest(
            {
                "run_id": run_id,
                "benchmark_name": "fixture",
                "scorer_name": "exact_match",
                "num_samples": 1,
                "expected_task_ids": ["layout"],
                "expected_task_count": 1,
                "expected_sample_count": 1,
            }
        )
    other.mkdir()
    (other / "saved.jsonl").write_bytes(original)
    identities = AccessStore(args.output / "identity")
    identities.register_workspace("alpha", "Alpha", root)
    identities.register_workspace("beta", "Beta", other)
    password = "browser-fixture-password"
    identities.bootstrap("admin", password, ["alpha", "beta"])
    admin_token = identities.login("admin", password)["token"]
    admin = identities.authenticate(admin_token, "alpha")
    invitation = None
    for role in ("viewer", "reviewer", "editor"):
        invite = identities.invite(admin, username=role, role=role)
        if role == "viewer":
            invitation = invite["token"]
        else:
            identities.accept_invitation(invite["token"], password)
    fixture_requests = []

    class FixtureHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            fixture_requests.append(
                json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            )
            content = "Hello world"
            if fixture_requests[-1]["messages"][0]["content"].startswith("Analyze only"):
                content = json.dumps(
                    {
                        "claims": [
                            {"text": "Recorded evidence", "kind": "evidence", "citations": [2]}
                        ],
                        "drafts": [
                            {
                                "operation": "assets.save",
                                "arguments": {
                                    "asset_id": "assistant-browser-proposed",
                                    "expected_version": 0,
                                    "content": {
                                        "type": "text",
                                        "name": "Assistant proposed prompt",
                                        "folder": "",
                                        "tags": [],
                                        "template": "Public prompt",
                                        "references": {},
                                        "config": {},
                                    },
                                },
                            }
                        ],
                    }
                )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in [
                {"choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]},
                {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                {
                    "choices": [],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
                },
            ]:
                self.wfile.write(
                    (
                        "data: "
                        + json.dumps(
                            {
                                "id": "constructed",
                                "model": "fixture",
                                "object": "chat.completion.chunk",
                                "created": 1,
                                **chunk,
                            }
                        )
                        + "\n\n"
                    ).encode()
                )
            self.wfile.write(b"data: [DONE]\n\n")

    native = ResearchService(root, resolve_credential=lambda _: "browser-fixture-secret")
    try:
        native.execute(
            "assets.save",
            {
                "asset_id": "prompt",
                "expected_version": 0,
                "content": {
                    "type": "text",
                    "name": "Saved prompt",
                    "template": "Public input",
                    "folder": "",
                    "tags": [],
                    "references": {},
                    "config": {},
                },
                "request_id": "seed-prompt",
            },
        )
        native.execute(
            "connections.save",
            {
                "connection_id": "fixture",
                "expected_version": 0,
                "content": {
                    "name": "Preparation only",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model": "fixture",
                    "credential_ref": "UNSET_BROWSER_FIXTURE_KEY",
                    "allowed_models": ["fixture"],
                    "capabilities": {"stream": True, "tools": False, "structured_output": False},
                },
                "request_id": "seed-connection",
            },
        )
        native.execute(
            "assets.save",
            {
                "asset_id": "fixture-task",
                "expected_version": 0,
                "content": {
                    "type": "text",
                    "name": "Fixture task",
                    "template": "{{problem}}",
                    "folder": "",
                    "tags": [],
                    "references": {},
                    "config": {},
                },
                "request_id": "fixture-task",
            },
        )
        with ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler) as receiver:
            thread = threading.Thread(target=receiver.serve_forever, daemon=True)
            thread.start()
            try:
                native.execute(
                    "connections.save",
                    {
                        "connection_id": "completed-fixture",
                        "expected_version": 0,
                        "content": {
                            "name": "Completed fixture",
                            "base_url": f"http://127.0.0.1:{receiver.server_port}/v1",
                            "model": "fixture",
                            "credential_ref": "BROWSER_FIXTURE_KEY",
                            "allowed_models": ["fixture"],
                            "capabilities": {
                                "stream": True,
                                "tools": False,
                                "structured_output": False,
                            },
                        },
                        "request_id": "completed-connection",
                    },
                )
                retained_trial = native.execute(
                    "trial.prepare",
                    {
                        "name": "Completed fixture trial",
                        "variants": [
                            {
                                "name": "chosen",
                                "prompt": {"id": "fixture-task", "version": 1},
                                "connection": {"id": "completed-fixture", "version": 1},
                                "variables": {"problem": "Fixture trial input"},
                                "skills": [],
                                "config": {},
                            }
                        ],
                        "limits": {
                            "max_calls": 1,
                            "max_output_tokens": 128,
                            "deadline_seconds": 10,
                        },
                        "request_id": "completed-trial",
                    },
                )
                native.execute(
                    "execution.start",
                    {"execution_id": retained_trial["id"], "request_id": "fixture-start"},
                )
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    status = native.execute("execution.get", {"execution_id": retained_trial["id"]})
                    if status["status"] not in {"prepared", "queued", "running"}:
                        break
                    time.sleep(0.02)
                assert status["status"] == "completed", status
                source = native.execute("observe", {"run_id": "saved"})["items"][0]["source"]
                assistant = native.execute(
                    "assistant.prepare",
                    {
                        "question": "Inspect and propose a prompt",
                        "sources": [source],
                        "queries": [
                            {"operation": "workflow.report", "arguments": {"source": source}}
                        ],
                        "allow_drafts": True,
                        "connection": {"id": "completed-fixture", "version": 1},
                        "limits": {
                            "max_calls": 1,
                            "max_output_tokens": 128,
                            "deadline_seconds": 10,
                        },
                        "request_id": "fixture-assistant",
                    },
                )
                native.execute(
                    "execution.start",
                    {"execution_id": assistant["id"], "request_id": "fixture-assistant-start"},
                )
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    state = native.execute("execution.get", {"execution_id": assistant["id"]})
                    if state["status"] not in {"prepared", "queued", "running"}:
                        break
                    time.sleep(0.02)
                assert state["status"] == "completed", state
            finally:
                receiver.shutdown()
                thread.join()
        case = native.execute(
            "create_case",
            {
                "name": "Fixture case",
                "manual": {
                    "problem": "Frozen fixture input",
                    "ground_truth": "Hello world",
                    "scorer_name": "exact_match",
                    "attachments": {},
                },
                "request_id": "fixture-case",
            },
        )
        native.execute(
            "freeze",
            {
                "name": "Fixture freeze",
                "members": [{"id": case["id"], "version": 1}],
                "request_id": "fixture-freeze",
            },
        )
        selected_source = native.execute("observe", {"run_id": "saved"})["items"][0]["source"]
        native.execute(
            "create_case",
            {
                "name": "Source fixture case",
                "source": selected_source,
                "request_id": "source-fixture-case",
            },
        )
        metric_rubric = native.execute(
            "put_rubric",
            {
                "definition": {
                    "name": "Completeness",
                    "version": "1",
                    "dimensions": [
                        {
                            "name": "complete",
                            "type": "boolean",
                            "description": "Nonempty public answer",
                        }
                    ],
                },
                "request_id": "metric-rubric",
            },
        )
        native.execute(
            "evaluator.save",
            {
                "evaluator_id": "fixture-evaluator",
                "expected_version": 0,
                "content": {
                    "name": "Fixture evaluator",
                    "kind": "builtin",
                    "input_scope": "observation",
                    "rubric_id": metric_rubric["id"],
                    "dimension": "complete",
                    "protocol": {
                        "dataset_revision": "a" * 40,
                        "answer_type": "exactMatch",
                        "scope": "development",
                    },
                    "program": {"operator": "nonempty", "argument": None},
                    "connection": None,
                },
                "request_id": "metric-evaluator",
            },
        )
        native.execute(
            "evaluation.rule_save",
            {
                "rule_id": "fixture-rule",
                "expected_version": 0,
                "content": {
                    "name": "Fixture rule",
                    "evaluator": {"id": "fixture-evaluator", "version": 1},
                    "run_ids": ["saved"],
                    "filters": {},
                    "sampling": {"rate": 1, "seed": "browser"},
                    "limit": 1,
                    "max_calls": 1,
                    "enabled": True,
                },
                "request_id": "metric-rule",
            },
        )
        native.execute(
            "evaluation.run",
            {"rule_id": "fixture-rule", "version": 1, "request_id": "metric-score"},
        )
    finally:
        native.close()
    object_puts = []
    os.environ["BROWSER_OBJECT_KEY"] = "browser-object-secret"
    object_root = args.output / "object-storage"
    object_app = create_object_app(object_root, credential_ref="BROWSER_OBJECT_KEY")

    @object_app.middleware("http")
    async def record_objects(request, call_next):
        if request.method == "PUT":
            object_puts.append(request.url.path)
        return await call_next(request)

    dotenv = args.output / "server.env"
    dotenv.write_text(
        "BROWSER_OBJECT_KEY=browser-object-secret\nBROWSER_FIXTURE_KEY=browser-fixture-secret\n"
    )
    dotenv.chmod(0o600)
    servers = []

    def serve(application):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(32)
        server = uvicorn.Server(uvicorn.Config(application, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        servers.append((server, thread, sock))
        until = time.monotonic() + 15
        while not server.started and thread.is_alive() and time.monotonic() < until:
            time.sleep(0.03)
        assert server.started
        return f"http://127.0.0.1:{sock.getsockname()[1]}"

    def stop_servers():
        for server, thread, sock in reversed(servers):
            server.should_exit = True
            thread.join(20)
            sock.close()
            assert not thread.is_alive()
        servers.clear()

    continuation_receiver = None
    continuation_thread = None
    try:
        continuation_receiver = ThreadingHTTPServer(
            ("127.0.0.1", receiver.server_port), FixtureHandler
        )
        continuation_thread = threading.Thread(
            target=continuation_receiver.serve_forever, daemon=True
        )
        continuation_thread.start()
        object_url = serve(object_app)
        app = create_app(
            results_dir=root,
            configs_dir=args.output / "configs",
            dotenv_path=dotenv,
            object_targets={
                "archive": {"url": object_url + "/objects", "credential_ref": "BROWSER_OBJECT_KEY"}
            },
        )
        local = serve(app)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(local + "/research?run=live-index")
            for count in (100, 200, 205):
                page.get_by_role("button", name="Index next batch", exact=True).click()
                expect(page.get_by_text(f"{count} indexed", exact=False)).to_be_visible()
            with page.expect_response(
                lambda r: r.url.endswith("/operations/index.query")
            ) as index_page:
                page.get_by_role("button", name="Next index page", exact=True).click()
            assert index_page.value.json()["total"] == 205
            assert index_page.value.json()["items"][0]["source"]["line"] == 51
            page.get_by_role("textbox", name="Index view name", exact=True).fill(
                "Recorded failures"
            )
            page.get_by_role("button", name="Save index view", exact=True).click()
            expect(page.get_by_role("button", name="Save index view", exact=True)).to_be_enabled()
            page.reload()
            expect(page.get_by_text("205 indexed", exact=False)).to_be_visible()
            page.get_by_role("button", name="Inspect indexed source", exact=True).first.click()
            expect(
                page.get_by_role("tab", name="Workflow & information flow", exact=True)
            ).to_be_visible()
            assert "source=" in page.url
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_function("document.documentElement.scrollWidth <= innerWidth + 1")
            page.screenshot(path=str(args.output / "native-index-mobile.png"), full_page=True)
            page.set_viewport_size({"width": 1440, "height": 1000})
            page.goto(local + "/research?run=saved")
            page.get_by_role("button", name="Search", exact=True).click()
            page.get_by_role("button", name="Inspect", exact=True).first.click()
            page.get_by_role("tab", name="Workflow & information flow", exact=True).click()
            expect(page.get_by_text("Call tree", exact=True)).to_be_visible()
            page.get_by_text("Full evidence graph", exact=True).click()
            expect(page.get_by_label("Agent information-flow graph", exact=True)).to_be_visible()
            page.locator('[data-node-id="output"]').click()
            expect(page.get_by_text("Event details", exact=True)).to_be_visible()
            saved_link = page.url
            assert "wf_digest=" in saved_link and "source=" in saved_link
            page.reload()
            expect(page.get_by_text("Event details", exact=True)).to_be_visible()
            assert "PRIVATE-REFERENCE-SENTINEL" not in page.content()
            page.screenshot(path=str(args.output / "workflow-native-desktop.png"), full_page=True)
            page.goto(local + "/studio")
            page.get_by_role("textbox", name="Asset ID", exact=True).fill("browser-prompt")
            page.get_by_role("textbox", name="Asset name", exact=True).fill("Browser prompt")
            page.get_by_role("textbox", name="Prompt template", exact=True).fill("Public question")
            page.get_by_role("button", name="Save version", exact=True).click()
            expect(page.get_by_text("Asset version saved", exact=True)).to_be_visible()
            page.get_by_role("button", name="Load publication events", exact=True).click()
            expect(page.get_by_text("browser-prompt", exact=True).last).to_be_visible()
            page.get_by_role("tab", name="Controlled trials", exact=True).click()

            def choose(label, text):
                page.get_by_role("combobox", name=label, exact=True).click()
                page.get_by_title(text, exact=True).last.click()
                page.keyboard.press("Escape")

            choose("Trial prompt", "Saved prompt · v1")
            choose("Trial connection", "Preparation only")
            page.get_by_role("textbox", name="Variant A variables", exact=True).fill("{}")
            page.get_by_role("checkbox", name="Compare variant B", exact=True).uncheck()
            page.get_by_role("button", name="Prepare trial", exact=True).click()
            expect(
                page.get_by_role("button", name="Run admitted trial", exact=True)
            ).to_be_enabled()
            page.get_by_role("button", name="Cancel", exact=True).click()
            expect(
                page.get_by_role("button", name="Run admitted trial", exact=True)
            ).to_be_disabled()
            page.get_by_role("tab", name="Frozen experiments and gates", exact=True).click()
            expect(
                page.get_by_role("combobox", name="Experiment frozen cases", exact=True)
            ).to_be_visible()
            page.get_by_role("tab", name="Evaluators and calibration", exact=True).click()
            expect(page.get_by_role("textbox", name="Evaluator ID", exact=True)).to_be_visible()
            page.screenshot(path=str(args.output / "studio-desktop.png"), full_page=True)
            page.goto(local + "/studio?" + "tab=trials&execution=" + retained_trial["id"])
            page.get_by_role("button", name="Save variant and open experiment", exact=True).click()
            expect(
                page.get_by_role("combobox", name="Saved trial selections", exact=True)
            ).to_be_visible()
            choose("Experiment frozen cases", "Fixture freeze · 1 cases")
            page.get_by_role("button", name="Prepare experiment", exact=True).click()
            expect(
                page.get_by_role("button", name="Submit admitted experiment", exact=True)
            ).to_be_enabled()
            assert "selection=" in page.url
            page.reload()
            expect(
                page.get_by_role("combobox", name="Saved trial selections", exact=True)
            ).to_be_visible()
            expect(
                page.get_by_text("Completed fixture trial · chosen · v1", exact=True).last
            ).to_be_visible()
            page.screenshot(
                path=str(args.output / "studio-selected-trial-handoff.png"), full_page=True
            )
            choose("Gate baseline run", long_runs[0])
            choose("Gate candidate run", long_runs[1])
            with page.expect_response(
                lambda r: r.url.endswith("/operations/experiment.population")
            ) as population_response:
                page.get_by_role("button", name="Inspect saved run populations", exact=True).click()
            assert all(
                r["population"]["valid_scored_samples"] == 1
                for r in population_response.value.json()["runs"]
            )
            expect(
                page.get_by_role("button", name="Inspect saved run populations", exact=True)
            ).to_be_enabled()
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_function("document.documentElement.scrollWidth <= innerWidth + 1")
            page.screenshot(
                path=str(args.output / "long-run-populations-mobile.png"), full_page=True
            )
            page.set_viewport_size({"width": 1440, "height": 1000})
            page.goto(local + "/monitoring")
            choose("Metric runs", "saved")
            page.get_by_role("button", name="Query evidence", exact=True).click()
            expect(page.get_by_text("Checked metric result", exact=True)).to_be_visible()
            page.get_by_role("link", name="Source fixture case · v1", exact=True).click()
            expect(page.get_by_text("Case history", exact=True)).to_be_visible()
            assert "PRIVATE-REFERENCE-SENTINEL" not in page.content()
            page.screenshot(path=str(args.output / "monitoring-case-drilldown.png"), full_page=True)
            page.goto(local + "/monitoring")
            choose("Metric runs", "saved")
            choose("Metric population", "Evaluator scores")
            page.get_by_role("textbox", name="Rubric ID", exact=True).fill(metric_rubric["id"])
            page.get_by_role("textbox", name="Score dimension", exact=True).fill("complete")
            with page.expect_response(
                lambda response: response.url.endswith("/operations/metrics.query")
            ) as metric_response:
                page.get_by_role("button", name="Query evidence", exact=True).click()
            metric_result = metric_response.value.json()
            (args.output / "evaluator-metric-response.json").write_text(
                json.dumps(metric_result, indent=2)
            )
            assert metric_result["values"][0]["value"] == 1
            expect(page.get_by_text("Checked metric result", exact=True)).to_be_visible()
            group_name = metric_result["values"][0]["group"]
            page.get_by_role("button", name=f"Inspect group: {group_name}", exact=True).click()
            expect(page.get_by_role("button", name="Show all groups", exact=True)).to_be_visible()
            page.get_by_text("pulse", exact=True).click()
            page.get_by_role("button", name="Add widget", exact=True).click()
            page.get_by_role("tab", name="Dashboards", exact=True).click()
            page.get_by_role("button", name="Save dashboard", exact=True).click()
            choose("Saved dashboard", "Quality dashboard · v1")
            page.get_by_role("tab", name="Alerts and inbox", exact=True).click()
            page.get_by_role("button", name="Save alert", exact=True).click()
            expect(page.get_by_role("button", name="Evaluate window", exact=True)).to_be_visible()
            page.get_by_role("button", name="Evaluate window", exact=True).click()
            expect(page.get_by_text("Alert poller:", exact=False)).to_be_visible()
            page.goto(local + "/governance")
            page.get_by_role("tab", name="Export and recovery", exact=True).click()
            choose("Governance runs", "saved")
            page.get_by_role("button", name="Prepare durable export", exact=True).click()
            expect(
                page.get_by_role("button", name="Start or resume export", exact=True)
            ).to_be_enabled()
            page.get_by_role("button", name="Start or resume export", exact=True).click()
            expect(
                page.get_by_role("button", name="Start or resume export", exact=True)
            ).to_be_disabled()
            choose("Object export destination", "archive (http-immutable-v1)")
            page.get_by_role("button", name="Prepare object publication", exact=True).click()
            advance = page.get_by_role("button", name="Verify or upload next object", exact=True)
            expect(advance).to_be_enabled()
            for _ in range(2):
                with page.expect_response(
                    lambda r: r.url.endswith("/operations/export.publish_step")
                ):
                    advance.click()
                expect(
                    page.get_by_role("button", name="Refresh object exports", exact=True)
                ).to_be_enabled()
            expect(
                page.get_by_text("completed · verified selected source snapshot", exact=False)
            ).to_be_visible()
            page.get_by_role("textbox", name="Export schedule name", exact=True).fill(
                "browser-hourly"
            )
            page.get_by_role("button", name="Save export schedule", exact=True).click()
            scheduled = page.get_by_role("button", name="Advance scheduled exports", exact=True)
            expect(scheduled).to_be_enabled()
            for _ in range(8):
                with page.expect_response(
                    lambda r: r.url.endswith("/operations/export.schedule_tick")
                ) as response:
                    scheduled.click()
                progress = response.value.json()["schedules"]
                expect(
                    page.get_by_role("button", name="Refresh object exports", exact=True)
                ).to_be_enabled()
                if progress and progress[0]["status"] == "completed":
                    break
            assert progress[0]["status"] == "completed", progress
            assert len(object_puts) == 4 and len(set(object_puts)) == 4
            with sqlite3.connect(object_root / "objects.sqlite3") as index:
                hashes = [row[0] for row in index.execute("SELECT sha256 FROM objects")]
            assert len(hashes) == 4
            object_bytes = [(object_root / "blobs" / sha[:2] / sha).read_bytes() for sha in hashes]
            assert all(
                secret not in b"".join(object_bytes).decode()
                for secret in ["PRIVATE-REFERENCE-SENTINEL", "browser-object-secret"]
            )
            page.get_by_role("button", name="Create bounded backup", exact=True).click()
            expect(
                page.get_by_role("button", name="Download private bundle", exact=True)
            ).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(args.output / "governance-mobile.png"), full_page=True)
            page.set_viewport_size({"width": 1440, "height": 1000})
            page.goto(local + "/assistant")
            page.get_by_role("button", name="Reopen", exact=True).click()
            expect(page.get_by_text("Proposed assets.save", exact=True)).to_be_visible()
            page.get_by_role("button", name="Preview proposed draft", exact=True).click()
            expect(page.get_by_text("Validated native draft preview", exact=True)).to_be_visible()
            page.get_by_role("button", name="Approve this draft action", exact=True).click()
            expect(page.get_by_text("Native draft applied", exact=True)).to_be_visible()
            page.screenshot(path=str(args.output / "assistant-cited-draft.png"), full_page=True)
            question = "Explain this evidence in the same conversation"
            page.get_by_role("textbox", name="Assistant follow-up question", exact=True).fill(
                question
            )
            page.get_by_role("button", name="Prepare follow-up", exact=True).click()
            expect(
                page.get_by_role("button", name="Run admitted response", exact=True)
            ).to_be_enabled()
            page.get_by_role("button", name="Run admitted response", exact=True).click()
            expect(
                page.get_by_role("button", name="Run admitted response", exact=True)
            ).to_be_disabled()
            expect(page.get_by_text("Recorded evidence", exact=True)).to_have_count(2)
            page.get_by_role("button", name="Open conversation transcript", exact=True).click()
            expect(page.get_by_text(question, exact=True)).to_be_visible()
            page.reload()
            page.get_by_role("button", name="Reopen", exact=True).click()
            page.get_by_role("button", name="Open conversation transcript", exact=True).click()
            expect(page.get_by_text(question, exact=True)).to_be_visible()
            assert len(fixture_requests) == 3
            assert "PRIVATE-REFERENCE-SENTINEL" not in page.content()
            page.close()
            stop_servers()
            scoped_app = create_app(
                results_dir=root,
                configs_dir=args.output / "scoped-configs",
                identity_dir=identities.directory,
                workspace_id="alpha",
            )
            scoped = serve(scoped_app)

            def sign_in(role, token=None):
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                current = context.new_page()
                current.on("pageerror", lambda e: errors.append(str(e)))
                current.goto(scoped + "/research")
                current.get_by_role("button", name="Sign in", exact=True).click()
                current.get_by_role("textbox", name="Username", exact=True).fill(role)
                current.get_by_role("textbox", name="Password", exact=True).fill(password)
                if token:
                    current.get_by_role("textbox", name="Invitation token", exact=True).fill(token)
                current.get_by_role("button", name="OK", exact=True).click()
                expect(current.get_by_role("button", name="Sign out", exact=True)).to_be_visible()
                return context, current

            for role in ("viewer", "reviewer", "editor", "admin"):
                context, page = sign_in(role, invitation if role == "viewer" else None)
                page.goto(scoped + "/studio")
                if role in {"viewer", "reviewer"}:
                    expect(
                        page.get_by_role("button", name="Save version", exact=True)
                    ).to_be_disabled()
                else:
                    expect(
                        page.get_by_role("button", name="Save version", exact=True)
                    ).to_be_enabled()
                if role == "admin":
                    page.get_by_role("combobox", name="Workspace", exact=True).click()
                    page.get_by_title("Beta", exact=True).last.click()
                    expect(page).to_have_url(scoped + "/research")
                    page.get_by_role("combobox", name="Run", exact=True).click()
                    expect(page.get_by_title("saved", exact=True).last).to_be_visible()
                    page.keyboard.press("Escape")
                page.set_viewport_size({"width": 390, "height": 844})
                page.screenshot(path=str(args.output / f"{role}-mobile.png"), full_page=True)
                assert "PRIVATE-REFERENCE-SENTINEL" not in page.content()
                context.close()
            assert not errors, errors
            browser.close()
        assert (root / "saved.jsonl").read_bytes() == original
        assert len(fixture_requests) == 3
        report = {
            "constructed_evidence": True,
            "browser_errors": errors,
            "source_unchanged": True,
            "provider_calls": 0,
            "local_fixture_calls": len(fixture_requests),
            "selected_trial_handoff": True,
            "long_run_population_mobile_layout": True,
            "workflow_deep_link_reopen": True,
            "evaluator_monitoring": True,
            "case_drilldown": True,
            "assistant_query_citation_and_draft": True,
            "assistant_followup_canonical_reopen": True,
            "native_index_pages_saved_view_and_mobile": True,
            "roles": ["viewer", "reviewer", "editor", "admin"],
            "workspaces": 2,
            "mobile_width": 390,
            "trial_prepare_cancel": True,
            "durable_export": True,
            "object_publication": True,
            "scheduled_export": True,
            "local_object_puts": len(object_puts),
            "private_backup": True,
        }
        (args.output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))
    finally:
        stop_servers()
        if continuation_receiver is not None:
            continuation_receiver.shutdown()
            continuation_receiver.server_close()
            continuation_thread.join()


if __name__ == "__main__":
    main()
