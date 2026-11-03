"""Installed-wheel proof of Core hashing through actual Apollo/Diana consumers."""

import hashlib
import importlib
import importlib.metadata
import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def main():
    from alphaapollo.common.generation import local
    from alphadiana.harness.pi import harbor_results

    from alphacore.hashing import file_sha256
    from alphacore.identity import measure_package

    assert local.file_sha256 is harbor_results.file_sha256 is file_sha256
    report = {"status": "started", "packages": {}, "cases": []}
    for name in ("alphacore", "alphaapollo", "alphadiana"):
        module = importlib.import_module(name)
        assert Path(module.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
        report["packages"][name] = measure_package(module, name)
    assert all(
        "extra ==" in requirement for requirement in importlib.metadata.requires("alphacore") or []
    )
    assert "alphahebe" not in sys.modules
    assert "torch" not in sys.modules
    with tempfile.TemporaryDirectory(prefix="alpha-dual-consumer-") as temporary:
        root = Path(temporary)
        path = root / "artifact.gguf"

        class Properties(BaseHTTPRequestHandler):
            def do_GET(self):
                assert self.path == "/props"
                body = json.dumps(
                    {"model_path": str(path), "default_generation_settings": {"n_ctx": 128}}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Properties)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}/v1"
            for size in (0, 1, 1024 * 1024 + 17):
                path.write_bytes(bytes(range(256)) * (size // 256) + bytes(range(size % 256)))
                expected = hashlib.sha256(path.read_bytes()).hexdigest()
                identity = local.local_identity(
                    {
                        "artifact_path": str(path),
                        "artifact": {"sha256": expected},
                        "context_tokens": 128,
                    },
                    base,
                )
                entry = harbor_results._artifact_entry(path)
                assert identity["locally_verified"] == {
                    "artifact_sha256": expected,
                    "artifact_bytes": size,
                }
                assert identity["server_reported"]["status"] == "server_reported"
                assert entry == {
                    "path": str(path.resolve()),
                    "bytes": size,
                    "sha256": expected,
                    "access": "read_only_post_run",
                }
                report["cases"].append({"bytes": size, "sha256": expected})
            for call in (
                file_sha256,
                local.file_sha256,
                harbor_results.file_sha256,
                harbor_results._artifact_entry,
            ):
                try:
                    call(root / "missing")
                except FileNotFoundError:
                    pass
                else:
                    raise AssertionError("Missing input did not fail")
            try:
                local.local_identity(
                    {"artifact_path": str(path), "artifact": {"sha256": "0" * 64}}, base
                )
            except ValueError as error:
                assert "checksum mismatch" in str(error)
            else:
                raise AssertionError("Apollo accepted changed artifact bytes")
            path.chmod(0)
            try:
                for call in (
                    file_sha256,
                    local.file_sha256,
                    harbor_results.file_sha256,
                    harbor_results._artifact_entry,
                ):
                    try:
                        call(path)
                    except PermissionError:
                        pass
                    else:
                        raise AssertionError("Unreadable input did not fail")
            finally:
                path.chmod(0o600)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
    report.update(status="passed", shared_function_identity=True, failure_semantics_preserved=True)
    Path(sys.argv[1]).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "cases": report["cases"], "report": sys.argv[1]}))


if __name__ == "__main__":
    main()
