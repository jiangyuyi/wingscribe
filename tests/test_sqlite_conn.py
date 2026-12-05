import sqlite3

import pytest

from src.storage.sqlite_conn import backup_sqlite, open_sqlite


def test_open_sqlite_memory_and_file_pragmas(tmp_path):
    mem = open_sqlite(":memory:")
    try:
        assert mem.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
        assert mem.row_factory is sqlite3.Row
    finally:
        mem.close()

    db_path = tmp_path / "app.db"
    conn = open_sqlite(db_path, mode="rwc", wal=True, foreign_keys=True)
    try:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO items (name) VALUES ('sparrow')")
        conn.commit()
    finally:
        conn.close()

    ro = open_sqlite(db_path, mode="ro")
    try:
        row = ro.execute("SELECT name FROM items").fetchone()
        assert row["name"] == "sparrow"
        with pytest.raises(sqlite3.OperationalError):
            ro.execute("INSERT INTO items (name) VALUES ('readonly')")
    finally:
        ro.close()


def test_open_sqlite_rejects_invalid_mode():
    with pytest.raises(ValueError, match="Unsupported SQLite mode"):
        open_sqlite(":memory:", mode="invalid")


def test_backup_sqlite_creates_verified_copy(tmp_path):
    src_db = tmp_path / "source.db"
    conn = open_sqlite(src_db, mode="rwc", wal=True)
    try:
        conn.execute("CREATE TABLE t (x TEXT)")
        conn.execute("INSERT INTO t VALUES ('ok')")
        conn.commit()
    finally:
        conn.close()

    backup_path = backup_sqlite(src_db, tmp_path / "backups" / "copy.db")
    assert backup_path.is_file()

    verify = open_sqlite(backup_path, mode="ro")
    try:
        assert verify.execute("SELECT x FROM t").fetchone()["x"] == "ok"
    finally:
        verify.close()
