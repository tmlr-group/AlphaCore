"""Installed native queue, multimodal IO, prices and evaluator acceptance.

Only constructed sources and a loopback Langfuse profile are used. No models.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlencode


def main():
    import alphacore_gui.evaluation
    import alphadiana
    import httpx
    import uvicorn
    from alphacore_gui.evaluation.app import create_app
    from alphadiana.review import contracts
    from playwright.sync_api import expect, sync_playwright

    import alphacore
    from alphacore.services.langfuse import LangfuseProfile

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--engine-profile", type=Path, required=True)
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args()
    if args.installed:
        assert shutil.which("node") is None
        for module in (alphacore, alphadiana, alphacore_gui.evaluation):
            assert Path(module.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    root = args.output / "native"
    root.mkdir()
    artifacts = root / "saved" / "artifacts"
    artifacts.mkdir(parents=True)
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jWZkAAAAASUVORK5CYII="
    )
    (artifacts / "image.png").write_bytes(image)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=8000:cl=mono",
            "-t",
            "0.15",
            str(artifacts / "audio.wav"),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=32x32:r=5",
            "-t",
            "0.4",
            "-c:v",
            "libvpx",
            str(artifacts / "video.webm"),
        ],
        check=True,
    )
    (artifacts / "unsafe.html").write_text("<script>window.ATTACHMENT_EXECUTED=true</script>")
    refs = {
        name: {"path": name, "sha256": hashlib.sha256((artifacts / name).read_bytes()).hexdigest()}
        for name in ("image.png", "audio.wav", "video.webm", "unsafe.html")
    }
    record = {
        "task_id": "media-task",
        "attempt_id": "physical-media",
        "sample_index": 0,
        "problem": "Constructed public task",
        "predicted": "zero",
        "raw_output": "α" * 70000,
        "trajectory": [
            {
                "role": "assistant",
                "content": "# Native payload heading\n\n![Remote](https://remote.invalid/payload.png)\n<script>window.PAYLOAD_EXECUTED=true</script>",
            }
        ],
        "task_attachments": refs,
        "metadata": {"execution_id": "physical-media", "cost_usd": 0},
        "score": 0,
        "correct": False,
        "score_status": "scored",
        "scorer_name": "exact_match",
        "scorer_config": {},
        "request_messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": "https://remote.invalid/never-fetch"},
                    }
                ],
            }
        ],
        "ground_truth": "PROTECTED-MEDIA-REFERENCE",
    }
    source_raw = (contracts.canonical(record) + "\n").encode()
    (root / "saved.jsonl").write_bytes(source_raw)
    capture = {
        "schema_version": 1,
        "scope": "single_workflow_provider_capture",
        "result_sha256": hashlib.sha256(source_raw).hexdigest(),
        "execution_id": "physical-media",
        "task_id": "media-task",
        "sample_index": 0,
        "complete": True,
        "requests": [
            {
                "call_id": "one",
                "request": {
                    "model": "fixture",
                    "messages": [{"role": "user", "content": "Constructed public task"}],
                },
                "response": {},
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 0,
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                },
                "status_code": 200,
            }
        ],
    }
    (root / "saved.provider-capture.json").write_text(json.dumps(capture))
    queue_raw = b"".join(
        (
            contracts.canonical(
                {
                    "task_id": str(i),
                    "attempt_id": f"physical-{i}",
                    "problem": "Constructed input",
                    "predicted": "output",
                    "score": 0,
                    "correct": False,
                }
            )
            + "\n"
        ).encode()
        for i in range(205)
    )
    (root / "queue.jsonl").write_bytes(queue_raw)
    keys = LangfuseProfile(args.engine_profile)._values()
    dotenv = args.output / "server.env"
    dotenv.write_text(
        "OBS_PUBLIC=" + keys["public_key"] + "\nOBS_SECRET=" + keys["secret_key"] + "\n"
    )
    dotenv.chmod(0o600)
    app = create_app(
        results_dir=root,
        configs_dir=args.output / "configs",
        dotenv_path=dotenv,
        observation_targets={
            "local": {
                "base_url": "http://127.0.0.1:19300",
                "project_id": keys["project_id"],
                "public_key_ref": "OBS_PUBLIC",
                "secret_key_ref": "OBS_SECRET",
            }
        },
    )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30)

    def operation(name, arguments=None):
        response = client.post("/api/research/operations/" + name, json=arguments or {})
        assert response.status_code == 200, (name, response.status_code, response.text[:500])
        return response.json()

    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        source = operation("observe", {"run_id": "saved"})["items"][0]["source"]
        rubric = operation(
            "put_rubric",
            {
                "definition": {
                    "name": "Complete",
                    "version": "1",
                    "dimensions": [
                        {"name": "complete", "type": "boolean", "description": "Nonempty"}
                    ],
                },
                "request_id": "rubric",
            },
        )
        definition = {
            "name": "Complete",
            "kind": "builtin",
            "input_scope": "observation",
            "rubric_id": rubric["id"],
            "dimension": "complete",
            "protocol": {
                "dataset_revision": "a" * 40,
                "answer_type": "exactMatch",
                "scope": "development",
            },
            "program": {"operator": "nonempty", "argument": None},
            "connection": None,
        }
        operation(
            "evaluator.save",
            {
                "evaluator_id": "complete",
                "expected_version": 0,
                "content": definition,
                "request_id": "definition",
            },
        )
        rule = {
            "name": "Browser live rule",
            "evaluator": {"id": "complete", "version": 1},
            "run_ids": ["queue"],
            "filters": {},
            "sampling": {"rate": 1, "seed": "fixed"},
            "limit": 1000,
            "max_calls": 0,
            "enabled": True,
        }
        operation(
            "evaluation.rule_save",
            {
                "rule_id": "selected-samples",
                "expected_version": 0,
                "content": rule,
                "request_id": "rule",
            },
        )
        catalog = {
            "name": "Constructed prices",
            "currency": "USD",
            "as_of": "2026-11-15",
            "source": "Declared local fixture",
            "models": [
                {
                    "model": "fixture",
                    "provider": "local",
                    "usd_per_million": dict.fromkeys(
                        ("input", "output", "cache_read", "cache_write"), 2
                    ),
                }
            ],
        }
        operation(
            "pricing.save",
            {
                "catalog_id": "local",
                "expected_version": 0,
                "content": catalog,
                "request_id": "catalog",
            },
        )
        errors = []
        remote_requests = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "request",
                lambda req: (
                    remote_requests.append(req.url) if "remote.invalid" in req.url else None
                ),
            )
            page.goto(
                f"http://127.0.0.1:{port}/research?"
                + urlencode({"run": "saved", "source": json.dumps(source), "tab": "media"})
            )
            expect(page.get_by_text("This preview is partial.", exact=False)).to_be_visible()
            page.get_by_role("button", name="Read public payload", exact=True).click()
            expect(page.get_by_text("Partial", exact=False).last).to_be_visible()
            with page.expect_download() as download:
                page.get_by_role("button", name="Download full public payload", exact=True).click()
            assert Path(download.value.path()).read_bytes() == ("α" * 70000).encode()
            page.get_by_label("Public payload path", exact=True).fill('["trajectory",0,"content"]')
            page.get_by_role("button", name="Read public payload", exact=True).click()
            page.get_by_label("Public payload view", exact=True).click()
            page.get_by_text("Markdown source", exact=True).last.click()
            expect(
                page.get_by_role("heading", name="Native payload heading", exact=True)
            ).to_be_visible()
            assert page.evaluate("window.PAYLOAD_EXECUTED===undefined")
            page.get_by_role("button", name="Compare public payloads", exact=True).click()
            expect(page.get_by_text('"first_different_byte": 0', exact=False)).to_be_visible()
            for name, tag in [
                ("image.png", "img"),
                ("audio.wav", "audio"),
                ("video.webm", "video"),
            ]:
                row = page.get_by_role("listitem").filter(has_text=name)
                row.get_by_role("button", name="Open attachment").click()
                if tag == "img":
                    expect(page.get_by_alt_text("Selected source attachment")).to_be_visible()
                    page.wait_for_function(
                        "document.querySelector('img[alt=\"Selected source attachment\"]')"
                        ".naturalWidth > 0"
                    )
                else:
                    expect(page.locator(tag)).to_be_visible()
                    page.locator(tag).evaluate("element=>element.load()")
                    page.wait_for_function(
                        "tag=>{const e=document.querySelector(tag);"
                        "return e.readyState>=1&&e.duration>0}",
                        arg=tag,
                    )
                assert page.locator(tag).evaluate('(element)=>element.src.startsWith("blob:")')
            page.get_by_role("listitem").filter(has_text="unsafe.html").get_by_role(
                "button", name="Open attachment"
            ).click()
            assert page.evaluate("window.ATTACHMENT_EXECUTED===undefined")
            page.get_by_label("Upload source supplement").set_input_files(
                {"name": "supplement.png", "mimeType": "image/png", "buffer": image}
            )
            expect(page.get_by_text("supplement.png", exact=True)).to_be_visible()
            assert any(
                row["kind"] == "uploaded_supplement"
                for row in operation("media.list", {"source": source})["items"]
            )
            assert not remote_requests
            page.get_by_role("tab", name="Prices and estimates", exact=True).click()
            page.get_by_label("Price catalog", exact=True).click()
            page.get_by_text("Constructed prices v1", exact=True).click()
            page.get_by_role("button", name="Freeze price report", exact=True).click()
            expect(page.get_by_text('"total_estimate_usd": "0.00002"', exact=False)).to_be_visible()
            with page.expect_download() as frozen:
                page.get_by_role("button", name="Download price report", exact=True).click()
            frozen_report = json.loads(Path(frozen.value.path()).read_text())
            assert frozen_report["content"]["catalog"]["version"] == 1
            operation(
                "pricing.save",
                {
                    "catalog_id": "local",
                    "expected_version": 1,
                    "content": {
                        **catalog,
                        "models": [
                            {
                                **catalog["models"][0],
                                "usd_per_million": dict.fromkeys(
                                    ("input", "output", "cache_read", "cache_write"), 3
                                ),
                            }
                        ],
                    },
                    "request_id": "v2",
                },
            )
            assert operation("pricing.report", {"report_id": frozen_report["id"]}) == frozen_report
            page.goto(f"http://127.0.0.1:{port}/research?run=queue")
            page.get_by_label("Remote index destination", exact=True).click()
            page.get_by_text("local", exact=True).last.click()
            page.get_by_role("button", name="Create index stream", exact=True).click()
            expect(
                page.get_by_role("button", name="Collect source batch", exact=True)
            ).to_be_enabled()
            stream = operation("mirror.streams")[0]
            sid = stream["id"]
            for _ in range(3):
                with page.expect_response(
                    lambda response: response.url.endswith("/operations/mirror.collect")
                ) as reply:
                    page.get_by_role("button", name="Collect source batch", exact=True).click()
                assert reply.value.status == 200
                expect(
                    page.get_by_role("button", name="Collect source batch", exact=True)
                ).to_be_enabled()
            for i in range(90):
                with page.expect_response(
                    lambda response: response.url.endswith("/operations/mirror.advance")
                ) as reply:
                    page.get_by_role("button", name="Publish or reconcile", exact=True).click()
                assert reply.value.status == 200
                if operation("mirror.stream", {"stream_id": sid})["content"]["visible"] == 205:
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("remote queue did not drain")
            expect(page.get_by_text("205 / 205 source events verified", exact=True)).to_be_visible()
            page.get_by_role("button", name="Pause remote index", exact=True).click()
            expect(
                page.get_by_role("button", name="Resume remote index", exact=True)
            ).to_be_visible()
            for i in range(150):
                with page.expect_response(
                    lambda response: response.url.endswith("/operations/mirror.purge")
                ):
                    page.get_by_role("button", name="Purge paused mirror", exact=True).click()
                if operation("mirror.stream", {"stream_id": sid})["content"]["status"] == "purged":
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("owned mirror deletion not visible")
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_function("document.documentElement.scrollWidth <= 391")
            page.screenshot(path=str(args.output / "remote-mobile.png"), full_page=True)
            assert page.evaluate("document.documentElement.scrollWidth") <= 391
            page.goto(f"http://127.0.0.1:{port}/studio?tab=evaluators")
            # Studio tab uses the router's canonical label; open it if needed.
            if page.get_by_role("tab", name="Evaluations", exact=True).count():
                page.get_by_role("tab", name="Evaluations", exact=True).click()
            expect(
                page.get_by_role("button", name="Activate evaluator lifecycle", exact=True)
            ).to_be_enabled()
            page.get_by_role("button", name="Activate evaluator lifecycle", exact=True).click()
            expect(
                page.get_by_role("button", name="Advance evaluator lifecycle", exact=True)
            ).to_be_enabled()
            page.get_by_role("button", name="Advance evaluator lifecycle", exact=True).click()
            expect(page.get_by_text("100 / 100", exact=True)).to_be_visible()
            page.get_by_role("button", name="Pause evaluator", exact=True).click()
            expect(page.get_by_role("button", name="Resume evaluator", exact=True)).to_be_visible()
            page.get_by_role("button", name="Resume evaluator", exact=True).click()
            expect(page.get_by_role("button", name="Pause evaluator", exact=True)).to_be_visible()
            page.get_by_role("button", name="Retire evaluator", exact=True).click()
            expect(page.get_by_text("retired", exact=True)).to_be_visible()
            page.screenshot(path=str(args.output / "evaluator-mobile.png"), full_page=True)
            assert page.evaluate("document.documentElement.scrollWidth") <= 391
            browser.close()
        assert (root / "saved.jsonl").read_bytes() == source_raw and (
            root / "queue.jsonl"
        ).read_bytes() == queue_raw
        assert not errors, errors
        report = {
            "installed": args.installed,
            "real_backend": True,
            "models": 0,
            "source_unchanged": True,
            "remote_queue_visible": 205,
            "paused_purged": True,
            "large_unicode_download_exact": True,
            "image_audio_video_blob_preview": True,
            "media_decoder_metadata_verified": True,
            "markdown_html_and_external_images_disabled": True,
            "source_bound_payload_diff": True,
            "unsafe_html_not_executed": True,
            "remote_url_not_fetched": True,
            "upload_supplement_distinct": True,
            "catalog_frozen_version": 1,
            "evaluator_lifecycle": "activation/admission/pause/resume/retire",
            "mobile_width": 390,
            "browser_errors": errors,
        }
        (args.output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))
    finally:
        client.close()
        server.should_exit = True
        thread.join(20)
        sock.close()


if __name__ == "__main__":
    main()
