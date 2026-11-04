"""Verify installed GUI HTTP resources against the actual public Apollo service."""

import importlib
import importlib.metadata
import json
import subprocess
import sys
import tempfile
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener


def main():
    origins = {}
    for name, distribution in (("alphacore_gui", "alphacore-gui"), ("alphaapollo", "alphaapollo")):
        module = importlib.import_module(name)
        origin = Path(module.__file__).resolve()
        expected = Path(
            importlib.metadata.distribution(distribution).locate_file(f"{name}/__init__.py")
        ).resolve()
        assert origin == expected and origin.is_relative_to(Path(sys.prefix).resolve()), origin
        origins[name] = str(origin)
    with tempfile.TemporaryDirectory(prefix="alpha-gui-apollo-") as temporary:
        outside = Path(temporary)
        registry = outside / "registry.json"
        registry.write_text(
            json.dumps(
                {
                    "version": 1,
                    "projects": [
                        {"id": "public", "name": "Public fixtures", "profiles": [], "runs": []}
                    ],
                }
            ),
            encoding="utf-8",
        )
        command = [
            sys.executable,
            "-I",
            "-m",
            "alphacore_gui",
            "--registry",
            str(registry),
            "--state",
            str(outside / "state"),
        ]
        with (outside / "stderr.log").open("w+") as errors:
            process = subprocess.Popen(
                command, cwd=outside, stdout=subprocess.PIPE, stderr=errors, text=True
            )
            try:
                # Startup is bounded even if the backend never prints readiness.
                import selectors

                selector = selectors.DefaultSelector()
                try:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    assert selector.select(timeout=15), "GUI did not become ready"
                    readiness = json.loads(process.stdout.readline())
                finally:
                    selector.close()
                url = readiness["url"]
                assert url.startswith("http://127.0.0.1:")
                browser = build_opener(HTTPCookieProcessor(CookieJar()))
                with browser.open(url + "/", timeout=3) as response:
                    assert response.status == 200 and b"Alpha" in response.read()
                with browser.open(url + "/api/v1/bootstrap", timeout=3) as response:
                    bootstrap = json.load(response)
                assert bootstrap["projects"] == [{"id": "public", "name": "Public fixtures"}]
                assert bootstrap["asset_sha256"] == readiness["asset_sha256"]
                assert bootstrap["profiles"] == []
                with browser.open(url + "/api/v1/tasks", timeout=3) as response:
                    assert json.load(response)["tasks"] == []
                # A genuine business rejection proves the mutation reaches Apollo.
                mutation = Request(
                    url + "/api/v1/tasks",
                    data=b"{}",
                    headers={
                        "Origin": url,
                        "Content-Type": "application/json",
                        "X-Alpha-Request": "1",
                    },
                )
                try:
                    browser.open(mutation, timeout=3)
                    raise AssertionError("Invalid task was accepted")
                except HTTPError as error:
                    with error:
                        assert error.code == 400
                        assert json.load(error)["error"]["code"] == "invalid_request"
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    raise AssertionError("GUI did not release its service on termination") from None
                if process.stdout:
                    process.stdout.close()
            assert process.returncode == 0
            # The same state can be reopened: no leaked service ownership lock.
            from alphacore_gui.providers import load_apollo

            service = load_apollo().TaskService(registry, outside / "state")
            service.shutdown()
    print(json.dumps({"checks": "passed", "origins": origins}, indent=2))


if __name__ == "__main__":
    main()
