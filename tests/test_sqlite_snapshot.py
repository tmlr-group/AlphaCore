"""SQLite snapshots enforce the byte budget against committed WAL contents."""

import sqlite3

import pytest

from alphacore.sqlite_snapshot import coordinated_sqlite_snapshot


def test_oversized_wal_snapshot_is_rejected_before_copying(tmp_path, monkeypatch):
    path = tmp_path / "source.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute("CREATE TABLE evidence (payload BLOB)")
        connection.execute("INSERT INTO evidence VALUES (zeroblob(1048576))")
        connection.commit()

        limit = 64 * 1024
        assert path.stat().st_size < limit
        connect = sqlite3.connect
        opened = []

        def track_connect(database, *args, **kwargs):
            opened.append(database)
            return connect(database, *args, **kwargs)

        monkeypatch.setattr(sqlite3, "connect", track_connect)
        with pytest.raises(ValueError, match="database snapshot exceeds size limit"):
            with coordinated_sqlite_snapshot({"source": path}, limit=limit):
                pytest.fail("oversized snapshot was accepted")

        assert opened == [path]
        connection.execute("INSERT INTO evidence VALUES (zeroblob(1))")
        connection.commit()
    finally:
        connection.close()
