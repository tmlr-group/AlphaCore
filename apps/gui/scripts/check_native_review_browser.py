"""Exercise the installed native review UI using deterministic saved evidence."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


def main():
    from alphadiana.benchmarks.base import BenchmarkTask
    from alphadiana.harness.base import AgentResponse
    from alphadiana.results.store import ResultStore
    from alphadiana.scorer.base import ScoreResult
    from playwright.sync_api import expect, sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8871)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    results = args.output / "results"
    store = ResultStore(
        str(results),
        "native-review",
        run_metadata={"scorer_name": "exact_match", "scorer_config": {}},
    )
    store.append(
        BenchmarkTask(
            "failure",
            "Return the verified result",
            "PRIVATE_REFERENCE_SENTINEL",
            {"private": "PRIVATE_REFERENCE_SENTINEL"},
        ),
        AgentResponse(
            answer="wrong",
            raw_output="An invalid comparison",
            trajectory=[
                {
                    "role": "assistant",
                    "content": "Check result",
                    "tool_calls": [
                        {"id": "call-1", "tool": "validate", "input": {"comparison": "train"}}
                    ],
                },
                {
                    "role": "tool",
                    "content": "invalid_train_comparison",
                    "tool_results": [
                        {"id": "call-1", "tool": "validate", "content": "invalid_train_comparison"}
                    ],
                },
                {"role": "assistant", "content": "wrong"},
            ],
        ),
        ScoreResult(False, 0, "PRIVATE_REFERENCE_SENTINEL", "wrong"),
        attempt_id="constructed-failure-attempt",
    )
    original = Path(store.path).read_bytes()
    base = f"http://127.0.0.1:{args.port}"
    log = (args.output / "server.log").open("w")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "alphacore_gui.evaluation",
            "--results-dir",
            str(results),
            "--configs-dir",
            str(args.output / "configs"),
            "--port",
            str(args.port),
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
        env=os.environ.copy(),
    )
    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError((args.output / "server.log").read_text())
            try:
                with urllib.request.urlopen(
                    base + "/api/research/capabilities", timeout=1
                ) as response:
                    assert json.load(response)["native_review"] is True
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError("dashboard did not start")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base + "/research?run=native-review")
            page.get_by_role("button", name="Search", exact=True).click()
            page.get_by_role("button", name="Inspect", exact=True).click()
            expect(page.get_by_text("Inspector · failure", exact=True)).to_be_visible()
            page.get_by_role("tab", name="Sequence", exact=True).click()
            page.get_by_role("button", name="2 · tool", exact=True).click()
            expect(page.get_by_text("invalid_train_comparison", exact=False).first).to_be_visible()
            assert "step=1" in page.url
            page.get_by_role("button", name="Queue", exact=True).click()
            page.get_by_role("button", name="Create review queue (1)", exact=True).click()
            page.get_by_role("dialog").get_by_role("button", name="OK", exact=True).click()
            page.get_by_role("textbox", name="Reviewer", exact=True).fill("local:Xuan")
            page.get_by_role("combobox", name="effect state", exact=True).click()
            page.get_by_role("combobox", name="effect state", exact=True).press("ArrowDown")
            page.get_by_role("combobox", name="effect state", exact=True).press("Enter")
            page.get_by_role("spinbutton", name="effect", exact=True).fill("-1")
            page.get_by_role("textbox", name="Review comment", exact=True).fill(
                "The comparison is invalid"
            )
            page.get_by_role("textbox", name="Correction", exact=True).fill(
                "Use a held-out comparison"
            )
            page.get_by_role("button", name="Save draft", exact=True).click()
            expect(page.get_by_text("Draft saved", exact=True)).to_be_visible()
            page.reload()
            expect(page.get_by_role("textbox", name="Review comment", exact=True)).to_have_value(
                "The comparison is invalid"
            )
            page.get_by_role("button", name="Accept review", exact=True).click()
            page.get_by_role("button", name="Create regression case", exact=True).click()
            page.get_by_role("dialog").get_by_role("button", name="OK", exact=True).click()
            page.get_by_role("tab", name="Cases & datasets (1)", exact=True).click()
            page.get_by_role("row").filter(has_text="failure regression").get_by_role(
                "checkbox"
            ).check()
            page.get_by_role("button", name="Freeze selected (1)", exact=True).click()
            expect(page.get_by_text("Dataset frozen", exact=True)).to_be_visible()
            expect(page.get_by_text("Regression cases · 1 cases", exact=True)).to_be_visible()
            page.screenshot(path=str(args.output / "native-review-desktop.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("tab", name="Inspect & review", exact=True).click()
            page.screenshot(path=str(args.output / "native-review-mobile.png"), full_page=True)
            assert "PRIVATE_REFERENCE_SENTINEL" not in page.content()
            assert not errors, errors
            browser.close()
        assert Path(store.path).read_bytes() == original
        summary = {
            "browser_errors": errors,
            "source_unchanged": True,
            "draft_refresh": True,
            "accepted_review": True,
            "frozen_cases": 1,
        }
        (args.output / "browser-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary))
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        log.close()


if __name__ == "__main__":
    main()
