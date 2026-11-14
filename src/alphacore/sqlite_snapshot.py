"""Coordinated bounded snapshots of explicitly caller-owned SQLite files."""

from __future__ import annotations

import sqlite3
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path


@contextmanager
def coordinated_sqlite_snapshot(databases, *, limit=64 * 1024 * 1024):
    """Hold all source writers while independently copying their committed state.

    Readers stay available. Sources are caller-authorized private database paths;
    this helper does not discover files or grant access to another directory.
    """
    if not isinstance(databases, dict) or not databases or len(databases) > 8:
        raise ValueError("snapshot requires 1–8 explicitly selected databases")
    normalized = {}
    for name, source in databases.items():
        path = Path(source)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
            raise ValueError("snapshot source must be a bounded regular SQLite file")
        if any(parent.is_symlink() for parent in path.parents):
            raise ValueError("snapshot sources must not traverse symbolic links")
        normalized[name] = path.resolve()
    with ExitStack() as resources:
        locks = []
        for path in sorted(set(normalized.values())):
            connection = sqlite3.connect(path, timeout=10)
            resources.callback(connection.close)
            connection.execute("BEGIN IMMEDIATE")
            page_count = connection.execute("PRAGMA page_count").fetchone()[0]
            page_size = connection.execute("PRAGMA page_size").fetchone()[0]
            if page_count * page_size > limit:
                raise ValueError("database snapshot exceeds size limit")
            locks.append(connection)
        with tempfile.TemporaryDirectory(prefix="alpha-sqlite-snapshot-") as temporary:
            snapshots = {}
            for index, (name, path) in enumerate(normalized.items()):
                destination = Path(temporary) / f"{index}.sqlite3"
                source = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
                target = sqlite3.connect(destination)
                try:
                    source.backup(target)
                finally:
                    target.close()
                    source.close()
                if destination.stat().st_size > limit:
                    raise ValueError("database snapshot exceeds size limit")
                snapshots[name] = destination
            try:
                yield snapshots
            finally:
                for connection in locks:
                    connection.rollback()
