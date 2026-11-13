"""Browser acceptance for installed native assets and scoped workspace clients.

Uses constructed saved evidence and preparation/cancellation only. No model or
external notification endpoint is started or invoked.
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import sys
import threading
import time
from pathlib import Path


def main():
    import uvicorn
    from alphacore_gui.evaluation.app import create_app
    from alphadiana.benchmarks.base import BenchmarkTask
    from alphadiana.harness.base import AgentResponse
    from alphadiana.research.service import ResearchService
    from alphadiana.results.store import ResultStore
    from alphadiana.scorer.base import ScoreResult
    from playwright.sync_api import expect, sync_playwright

    from alphacore.access import AccessStore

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
    native = ResearchService(root)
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
    finally:
        native.close()
    # Local operator profile exercises editing/trial/query/export widgets first.
    app = create_app(results_dir=root, configs_dir=args.output / "configs")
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

    try:
        local = serve(app)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(local + "/research?run=saved")
            page.get_by_role("button", name="Search", exact=True).click()
            page.get_by_role("button", name="Inspect", exact=True).first.click()
            page.get_by_role("tab", name="Workflow & information flow", exact=True).click()
            expect(page.get_by_role("radio", name="Call tree", exact=True)).to_be_visible()
            page.get_by_role("radio", name="Full evidence graph", exact=True).click()
            expect(page.get_by_label("Agent information-flow graph", exact=True)).to_be_visible()
            page.locator('[data-node-id="output"]').click()
            expect(page.get_by_role("heading", name="Event details", exact=True)).to_be_visible()
            saved_link = page.url
            assert "wf_digest=" in saved_link and "source=" in saved_link
            page.reload()
            expect(page.get_by_role("heading", name="Event details", exact=True)).to_be_visible()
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
            page.goto(local + "/monitoring")
            choose("Metric runs", "saved")
            page.get_by_role("button", name="Query evidence", exact=True).click()
            expect(page.get_by_text("Checked metric result", exact=True)).to_be_visible()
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
            page.get_by_role("button", name="Create bounded backup", exact=True).click()
            expect(
                page.get_by_role("button", name="Download private bundle", exact=True)
            ).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(args.output / "governance-mobile.png"), full_page=True)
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
        report = {
            "constructed_evidence": True,
            "browser_errors": errors,
            "source_unchanged": True,
            "provider_calls": 0,
            "roles": ["viewer", "reviewer", "editor", "admin"],
            "workspaces": 2,
            "mobile_width": 390,
            "trial_prepare_cancel": True,
            "durable_export": True,
            "private_backup": True,
        }
        (args.output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))
    finally:
        stop_servers()


if __name__ == "__main__":
    main()
