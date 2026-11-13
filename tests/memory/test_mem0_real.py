"""Opt-in real Mem0/Chroma test with only a local deterministic embedding service."""

from __future__ import annotations

import importlib.metadata
import json
import os
import subprocess
import sys
import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest


def _entries():
    from alphacore.memory import (
        MemoryEntry,
        MemoryKind,
        MemoryLifetime,
        MemoryProvenance,
        MemoryScope,
    )

    entries = []
    for namespace, task, run, persistent in (
        ("owner-a", "task", "run-1", False),
        ("owner-a", "task", "author-1", True),
        ("owner-a", "task", "author-2", True),
        ("owner-b", "task", "run-1", False),
        ("owner-a", "other-task", "run-1", False),
        ("owner-a", "task", "other-run", False),
    ):
        entries.append(
            MemoryEntry(
                kind=MemoryKind.RESULT,
                content="Exact approved result: 204; no rewritten text.",
                scope=MemoryScope(namespace_id=namespace, task_id=task, run_id=run),
                provenance=MemoryProvenance(actor_id="coordinator", source_event_id="event-1"),
                lifetime=MemoryLifetime.PERSISTENT if persistent else MemoryLifetime.RUN,
            )
        )
    return entries


def _worker(stage: str, config_path: Path):
    from alphacore.memory import DEFAULT_MEMORY_BACKENDS, canonical_entry_id

    config = json.loads(config_path.read_text())
    entries = _entries()
    with DEFAULT_MEMORY_BACKENDS.build("mem0", config) as adapter:
        _exercise(stage, adapter, config, entries, canonical_entry_id)
    adapter.close()
    from alphacore.memory import Mem0MemoryError

    with pytest.raises(Mem0MemoryError, match="closed"):
        adapter.query("approved result", reader=entries[0].scope)
    print(json.dumps({"stage": stage, "passed": True}))


def _exercise(stage, adapter, config, entries, canonical_entry_id):
    if stage == "write":
        for entry in entries:
            assert adapter.write(entry) == canonical_entry_id(entry)
        assert adapter.write(entries[0]) == canonical_entry_id(entries[0])
    if stage in {"write", "reopen"}:
        found = adapter.query("approved result", reader=entries[0].scope, top_k=10)
        assert set(found) == set(entries[:3])
        assert len(found) == 3  # Duplicate physical records do not duplicate recall.
        assert adapter.dedup(entries[0])
        later = entries[0].scope.model_copy(update={"run_id": "future-run"})
        assert set(adapter.query("approved result", reader=later, top_k=10)) == set(entries[1:3])
        for index in (3, 4, 5):
            found = adapter.query("approved result", reader=entries[index].scope, top_k=10)
            expected = entries[1:3] + [entries[5]] if index == 5 else [entries[index]]
            assert set(found) == set(expected)
    if stage == "tamper":
        from mem0 import Memory

        client = Memory.from_config(config)
        try:
            records = client.get_all(filters={"user_id": "owner-b"})["results"]
            assert len(records) == 1
            record = records[0]
            assert record["memory"] == entries[3].model_dump_json()
            assert record["metadata"]["alphaapollo_entry_id"] == canonical_entry_id(entries[3])
            assert record["metadata"]["alphaapollo_schema_version"] == 1
            assert record["metadata"]["alphaapollo_lifetime"] == "run"
            client.update(record["id"], metadata={"alphaapollo_entry_id": "corrupt"})
            assert adapter.query("approved result", reader=entries[3].scope) == ()
        finally:
            client.close()
    if stage == "embedding-error":
        from openai import BadRequestError

        with pytest.raises(BadRequestError):
            adapter.query("approved result", reader=entries[0].scope)
    if stage == "expire-delete":
        from alphacore.memory.interface import _utc_date

        assert adapter.write(entries[0], expires_on=_utc_date() - timedelta(days=1))
        adapter.write(entries[0])  # Journal replay must preserve expiration.
        assert set(adapter.query("approved result", reader=entries[0].scope)) == set(entries[1:3])
        assert adapter.delete(entries[0])
        assert not adapter.delete(entries[0])
        assert adapter.write(entries[1], expires_on=date.max)
        assert adapter.delete(entries[1])
    if stage == "after-delete":
        assert adapter.query("approved result", reader=entries[0].scope) == (entries[2],)
        assert adapter.query("approved result", reader=entries[4].scope) == (entries[4],)


@pytest.mark.skipif(
    os.environ.get("ALPHACORE_TEST_MEM0") != "1",
    reason="Set ALPHACORE_TEST_MEM0=1 with mem0ai==2.0.11 and chromadb==1.5.9 installed",
)
def test_real_mem0_chroma_reopens_exact_scoped_entries(tmp_path):
    assert importlib.metadata.version("mem0ai") == "2.0.11"
    assert importlib.metadata.version("chromadb") == "1.5.9"
    calls = []
    fail_embeddings = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(self.path)
            if self.path != "/v1/embeddings" or fail_embeddings.is_set():
                status = 400
                response = {
                    "error": {"message": "Deliberately refused", "type": "invalid_request_error"}
                }
            else:
                assert request["model"] == "deterministic-local-embedding"
                assert request["dimensions"] == 32
                status = 200
                response = {
                    "object": "list",
                    "model": request["model"],
                    "data": [
                        {"object": "embedding", "index": index, "embedding": [1.0] + [0.0] * 31}
                        for index, _ in enumerate(request["input"])
                    ],
                }
            data = json.dumps(response).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    endpoint = f"http://127.0.0.1:{server.server_port}/v1"
    config = {
        "llm": {
            "provider": "openai",
            "config": {
                "model": "forbidden-llm",
                "api_key": "local-test",
                "openai_base_url": endpoint,
            },
        },
        "embedder": {
            "provider": "openai",
            "config": {
                "model": "deterministic-local-embedding",
                "embedding_dims": 32,
                "api_key": "local-test",
                "openai_base_url": endpoint,
            },
        },
        "vector_store": {
            "provider": "chroma",
            "config": {
                "collection_name": "alpha_core_real_acceptance",
                "path": str(tmp_path / "chroma"),
            },
        },
        "history_db_path": str(tmp_path / "history.db"),
        "version": "v1.1",
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))
    env = {
        **os.environ,
        "MEM0_DIR": str(tmp_path / "mem0-home"),
        "MEM0_TELEMETRY": "False",
        "ANONYMIZED_TELEMETRY": "False",
        "NO_PROXY": "127.0.0.1,localhost",
    }
    try:
        for stage in (
            "write",
            "reopen",
            "expire-delete",
            "after-delete",
            "tamper",
            "embedding-error",
        ):
            if stage == "embedding-error":
                fail_embeddings.set()
            result = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).resolve()), stage, str(config_path)],
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
            )
            assert result.returncode == 0, result.stdout + result.stderr
        assert calls and set(calls) == {"/v1/embeddings"}
        assert (tmp_path / "chroma/chroma.sqlite3").stat().st_size > 0
        assert (tmp_path / "history.db").stat().st_size > 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive()


if __name__ == "__main__":
    _worker(sys.argv[1], Path(sys.argv[2]))
