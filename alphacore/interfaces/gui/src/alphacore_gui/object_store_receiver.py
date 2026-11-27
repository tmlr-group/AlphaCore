"""Optional local immutable object receiver for native Diana public exports.

Run explicitly with ``python -m alphacore_gui.object_store_receiver``. Ordinary imports,
offline analysis and the dashboard never start this service.
"""

import argparse
import hashlib
import hmac
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

LIMIT = 16 * 1024 * 1024


def create_app(directory, *, credential_ref="DIANA_OBJECT_WRITE_KEY"):
    from fastapi import FastAPI, HTTPException, Request, Response
    from starlette.concurrency import run_in_threadpool

    from alphacore.artifacts.store import ArtifactStore
    from alphacore.storage.files import read_bytes

    root = Path(directory).expanduser()
    if any(p.is_symlink() for p in (root, *root.parents)):
        raise ValueError("object receiver directory must not traverse symbolic links")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", credential_ref):
        raise ValueError("object receiver requires a server credential reference")
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o700)
    root = root.resolve()
    if (root / "blobs").is_symlink():
        raise ValueError("object blobs must not use a symbolic link")
    store = ArtifactStore(root / "blobs")
    database = root / "objects.sqlite3"
    if database.is_symlink():
        raise ValueError("object index must not use a symbolic link")
    with closing(sqlite3.connect(database)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in {0, 1}:
            raise ValueError("unsupported immutable object index schema")
        db.execute(
            "CREATE TABLE IF NOT EXISTS objects "
            "(key TEXT PRIMARY KEY,sha256 TEXT NOT NULL,bytes INTEGER NOT NULL)"
        )
        db.execute("PRAGMA user_version=1")
        db.commit()
    database.chmod(0o600)
    app = FastAPI(
        title="Diana immutable object receiver", docs_url=None, redoc_url=None, openapi_url=None
    )

    def authorize(request):
        secret = os.environ.get(credential_ref, "")
        if len(secret) < 8:
            raise HTTPException(503, "Object receiver credential is unavailable")
        actual = request.headers.get("Authorization", "")
        if not hmac.compare_digest(actual.encode(), ("Bearer " + secret).encode()):
            raise HTTPException(403, "Object receiver credential is required")

    def key_check(key):
        if len(key) > 512 or not all(
            re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?", p) for p in key.split("/")
        ):
            raise HTTPException(422, "Object key exceeds the admitted bounds")

    def load(key):
        with closing(sqlite3.connect(database)) as db:
            row = db.execute("SELECT sha256,bytes FROM objects WHERE key=?", (key,)).fetchone()
        if row is None:
            raise HTTPException(404, "Object is unavailable")
        sha256, size = row
        try:
            value = read_bytes(store.root, f"{sha256[:2]}/{sha256}", limit=LIMIT)
        except (OSError, ValueError):
            raise HTTPException(409, "Stored object is unavailable") from None
        if len(value) != size or hashlib.sha256(value).hexdigest() != sha256:
            raise HTTPException(409, "Stored object digest changed")
        return value, {"X-Diana-SHA256": sha256, "Content-Length": str(size)}

    @app.get("/health")
    def health():
        with closing(sqlite3.connect(database)) as db:
            healthy = db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        return {
            "profile": "http-immutable-v1",
            "schema": 1,
            "healthy": healthy,
            "node_runtime_required": False,
        }

    @app.api_route("/objects/{key:path}", methods=["HEAD", "GET"])
    async def get_object(key: str, request: Request):
        authorize(request)
        key_check(key)
        value, headers = await run_in_threadpool(load, key)
        return Response(
            content=b"" if request.method == "HEAD" else value,
            headers=headers,
            media_type="application/json",
        )

    def publish(key, value, digest):
        if (store.root / digest[:2]).is_symlink():
            raise HTTPException(409, "Object shard must not use a symbolic link")
        with closing(sqlite3.connect(database, timeout=10)) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM objects WHERE key=?", (key,)).fetchone():
                return Response(status_code=412)
            artifact = store.put(
                value, type_="diana.public-export", created_by="native-object-receiver"
            )
            if artifact.hash != digest:
                raise HTTPException(409, "Object digest changed during publication")
            db.execute("INSERT INTO objects VALUES (?,?,?)", (key, digest, len(value)))
            db.commit()
        return Response(status_code=201)

    @app.put("/objects/{key:path}")
    async def put_object(key: str, request: Request):
        authorize(request)
        key_check(key)
        declared = request.headers.get("X-Diana-SHA256", "")
        length = request.headers.get("Content-Length", "")
        if request.headers.get("If-None-Match") != "*" or not re.fullmatch(
            r"[0-9a-f]{64}", declared
        ):
            raise HTTPException(422, "Immutable PUT requires its precondition and SHA256")
        if not length.isascii() or not length.isdecimal() or not 0 <= int(length) <= LIMIT:
            raise HTTPException(413, "Object exceeds the admitted size")
        value = bytearray()
        async for chunk in request.stream():
            value.extend(chunk)
            if len(value) > LIMIT:
                raise HTTPException(413, "Object exceeds the admitted size")
        if len(value) != int(length) or hashlib.sha256(value).hexdigest() != declared:
            raise HTTPException(422, "Object length or digest differs")
        return await run_in_threadpool(publish, key, bytes(value), declared)

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--credential-ref", default="DIANA_OBJECT_WRITE_KEY")
    parser.add_argument("--port", type=int, default=9001)
    parser.add_argument("--doctor", action="store_true")
    args = parser.parse_args(argv)
    app = create_app(args.directory, credential_ref=args.credential_ref)
    if args.doctor:
        import json

        print(
            json.dumps(
                {
                    "profile": "http-immutable-v1",
                    "schema": 1,
                    "credential_configured": len(os.environ.get(args.credential_ref, "")) >= 8,
                    "autostart": False,
                }
            )
        )
        return 0
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
