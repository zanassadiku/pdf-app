"""Site-wide totals shown on the home page: files converted and bytes processed, counted from the first job.

A one-row SQLite table on its own volume (Redis is not persistent). The worker adds to it when a job
finishes successfully; the api only reads it. Nothing about the file itself is stored, only the two sums.
Every call is best-effort: a stats failure must never fail a conversion or a page.
"""
import logging
import sqlite3
import time
from pathlib import Path

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS totals (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  files INTEGER NOT NULL,
  bytes INTEGER NOT NULL,
  since REAL NOT NULL
);
"""


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    conn.executescript(SCHEMA)
    return conn


def record(path: Path, files: int, nbytes: int) -> None:
    """Add one finished job's file count and input size to the totals."""
    try:
        conn = _connect(path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT OR IGNORE INTO totals (id, files, bytes, since) VALUES (1, 0, 0, ?)", (time.time(),))
            conn.execute("UPDATE totals SET files = files + ?, bytes = bytes + ? WHERE id = 1",
                         (max(0, int(files)), max(0, int(nbytes))))
            conn.execute("COMMIT")
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - counting is never worth failing a job
        log.exception("could not record stats")


def read(path: Path) -> dict:
    """The totals, or zeros (and no start date) before the first job or if the store cannot be read."""
    empty = {"files": 0, "bytes": 0, "since": None}
    if not path.exists():
        return empty
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            row = conn.execute("SELECT files, bytes, since FROM totals WHERE id = 1").fetchone()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        log.exception("could not read stats")
        return empty
    return {"files": row[0], "bytes": row[1], "since": row[2]} if row else empty


def input_bytes(paths) -> int:
    """Total size of the given input files (missing ones count as 0)."""
    total = 0
    for p in paths:
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return total
