"""Shared I/O helpers: UTC timestamps, atomic writes, and read-only SQLite access."""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
from pathlib import Path


def utc_now() -> str:
    """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SSZ."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_bytes(path: Path | str, data: bytes) -> None:
    """Atomically write bytes via a sibling temporary file and os.replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.tmp.{os.getpid()}")
    try:
        with tmp_path.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def atomic_write_text(path: Path | str, text: str) -> None:
    """Atomically write UTF-8 text via a sibling temporary file and os.replace."""
    atomic_write_bytes(path, text.encode("utf-8"))


def connect_sqlite_readonly(db_path: Path | str) -> sqlite3.Connection:
    """Open an existing SQLite database strictly read-only without creating missing files."""
    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {path}")
    uri = f"{path.resolve().as_uri()}?mode=ro"
    return sqlite3.connect(uri, uri=True)
