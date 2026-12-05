"""Unified SQLite connection factory and integrity-checked backup helpers."""
import sqlite3
from pathlib import Path

DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_BUSY_TIMEOUT_MS = 30000


def open_sqlite(
    db_path: str | Path,
    *,
    mode: str = "rwc",
    row_factory=sqlite3.Row,
    wal: bool = False,
    foreign_keys: bool = False,
    check_same_thread: bool = False,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> sqlite3.Connection:
    """Open a SQLite connection with consistent timeout, WAL, and FK settings."""
    if mode not in {"ro", "rw", "rwc"}:
        raise ValueError(f"Unsupported SQLite mode: {mode}")

    is_memory = str(db_path) == ":memory:"
    if is_memory:
        conn = sqlite3.connect(":memory:", timeout=timeout, check_same_thread=check_same_thread)
    elif mode in {"ro", "rw"}:
        uri = Path(db_path).absolute().as_uri() + f"?mode={mode}"
        conn = sqlite3.connect(uri, uri=True, timeout=timeout, check_same_thread=check_same_thread)
    else:
        conn = sqlite3.connect(str(Path(db_path)), timeout=timeout, check_same_thread=check_same_thread)

    try:
        if row_factory is not None:
            conn.row_factory = row_factory
        conn.execute(f"PRAGMA busy_timeout={DEFAULT_BUSY_TIMEOUT_MS}")
        if wal and not is_memory and mode != "ro":
            conn.execute("PRAGMA journal_mode=WAL")
        if foreign_keys:
            conn.execute("PRAGMA foreign_keys=ON")
        return conn
    except BaseException:
        conn.close()
        raise


def backup_sqlite(
    source_db: str | Path,
    backup_path: str | Path,
    *,
    reset_journal_mode: bool = True,
    integrity_error_message: str = "Backup integrity check failed",
) -> Path:
    """Create a verified offline SQLite backup using SQLite's online backup API."""
    target_path = Path(backup_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    source = open_sqlite(source_db, mode="ro", row_factory=None)
    destination = open_sqlite(target_path, mode="rwc", row_factory=None)
    try:
        source.backup(destination)
        if reset_journal_mode:
            destination.execute("PRAGMA journal_mode=DELETE")
        if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError(integrity_error_message)
    finally:
        destination.close()
        source.close()
    return target_path
