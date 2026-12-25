"""Accounts: password hashing, email rules and the SQLite store (users, sessions, job history).

One short-lived connection per call; WAL mode. Only `api` touches this file.
"""
import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SCRYPT_N = 2**15  # tests lower this; verify_password reads n from the stored hash
SCRYPT_R = 8
SCRYPT_P = 1
_KEY_LEN = 32
_MAX_N = 2**20
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")
PASSWORD_MIN = 8
PASSWORD_MAX = 128
NAME_MAX = 60
HISTORY_PRUNE_AFTER = 30 * 86400  # the list keeps 30 days: after the download is gone a row shows as "expired"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  created_at REAL NOT NULL,
  name TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS password_resets (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS job_history (
  job_id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS history_user ON job_history(user_id, created_at DESC);
"""


@dataclass(frozen=True)
class User:
    id: int
    email: str
    password_hash: str
    name: str = ""


# ---------------------------------------------------------------- passwords and input rules
def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


class Busy(Exception):
    """Too many password hashes are running at once; the caller should answer 429."""


# Each scrypt (n=2**15, r=8) needs ~32 MiB and releases the GIL, so unbounded threads could exhaust the api's memory.
SCRYPT_SLOTS = threading.BoundedSemaphore(2)
SCRYPT_WAIT_SECONDS = 10.0


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    if not SCRYPT_SLOTS.acquire(timeout=SCRYPT_WAIT_SECONDS):
        raise Busy()
    try:
        return _scrypt_raw(password, salt, n, r, p)
    finally:
        SCRYPT_SLOTS.release()


def _scrypt_raw(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r + 1024 * 1024, dklen=_KEY_LEN)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return "$".join(["scrypt", str(SCRYPT_N), str(SCRYPT_R), str(SCRYPT_P), _b64(salt), _b64(key)])


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, key = stored.split("$")
        if algo != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        if not (2 <= n <= _MAX_N) or n & (n - 1) or r < 1 or p < 1:
            return False
        expected = base64.b64decode(salt, validate=True), base64.b64decode(key, validate=True)
        candidate = _scrypt(password, expected[0], n, r, p)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, expected[1])


@lru_cache(maxsize=1)
def _dummy() -> str:
    return hash_password(secrets.token_urlsafe(16))


def dummy_hash() -> str:
    """A real-cost hash nobody knows the password of: verifying against it costs the same as a real login."""
    return _dummy()


def normalize_email(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    email = raw.strip().lower()
    if len(email) > 254 or not EMAIL_RE.fullmatch(email):
        return None
    return email


def normalize_name(raw: object) -> str | None:
    """A display name: spaces collapsed, 1 to NAME_MAX characters, no control or invisible formatting characters."""
    if not isinstance(raw, str):
        return None
    name = " ".join(unicodedata.normalize("NFC", raw).split())
    if not 1 <= len(name) <= NAME_MAX or any(unicodedata.category(c)[0] == "C" for c in name):
        return None
    return name


def password_ok(password: object) -> bool:
    return isinstance(password, str) and PASSWORD_MIN <= len(password) <= PASSWORD_MAX


# ---------------------------------------------------------------- connection
@contextmanager
def connect(path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)  # autocommit: each statement is atomic
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        _add_name_column(conn)
        yield conn
    finally:
        conn.close()


def _add_name_column(conn: sqlite3.Connection) -> None:
    """Databases made before names existed get the column (existing users start with an empty name)."""
    if any(row["name"] == "name" for row in conn.execute("PRAGMA table_info(users)")):
        return
    try:
        conn.execute("ALTER TABLE users ADD COLUMN name TEXT NOT NULL DEFAULT ''")
    except sqlite3.OperationalError as exc:  # another connection added it first
        if "duplicate column" not in str(exc):
            raise


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _user(row: sqlite3.Row | None) -> User | None:
    return None if row is None else User(id=row["id"], email=row["email"], password_hash=row["password_hash"], name=row["name"])


# ---------------------------------------------------------------- users and sessions
def create_user(path: Path, email: str, password_hash: str, name: str = "") -> User | None:
    with connect(path) as conn:
        try:
            cur = conn.execute(
                "INSERT INTO users (email, password_hash, created_at, name) VALUES (?, ?, ?, ?)",
                (email, password_hash, time.time(), name),
            )
        except sqlite3.IntegrityError:
            return None
        return User(id=cur.lastrowid, email=email, password_hash=password_hash, name=name)


def set_name(path: Path, user_id: int, name: str) -> None:
    with connect(path) as conn:
        conn.execute("UPDATE users SET name = ? WHERE id = ?", (name, user_id))


def get_user_by_email(path: Path, email: str) -> User | None:
    with connect(path) as conn:
        return _user(conn.execute("SELECT id, email, password_hash, name FROM users WHERE email = ?", (email,)).fetchone())


def create_session(path: Path, user_id: int, ttl_seconds: float) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with connect(path) as conn:
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (_token_hash(token), user_id, now, now + ttl_seconds),
        )
    return token


def user_for_token(path: Path, token: str) -> User | None:
    if not token:
        return None
    with connect(path) as conn:
        row = conn.execute(
            "SELECT u.id, u.email, u.password_hash, u.name FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at > ?",
            (_token_hash(token), time.time()),
        ).fetchone()
    return _user(row)


def delete_session(path: Path, token: str) -> None:
    with connect(path) as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def purge_sessions(path: Path) -> int:
    with connect(path) as conn:
        return conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (time.time(),)).rowcount


def delete_user(path: Path, user_id: int) -> None:
    with connect(path) as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))  # sessions and history cascade


# ---------------------------------------------------------------- password resets
@contextmanager
def _transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def create_reset_token(path: Path, user_id: int, ttl_seconds: float) -> str:
    """A new single-use token; the user's earlier ones stop working and expired rows are purged."""
    token = secrets.token_urlsafe(32)
    now = time.time()
    with connect(path) as conn, _transaction(conn):
        conn.execute("DELETE FROM password_resets WHERE user_id = ? OR expires_at <= ?", (user_id, now))
        conn.execute(
            "INSERT INTO password_resets (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (_token_hash(token), user_id, now + ttl_seconds),
        )
    return token


def user_for_reset_token(path: Path, token: str) -> User | None:
    with connect(path) as conn:
        row = conn.execute(
            "SELECT u.id, u.email, u.password_hash, u.name FROM password_resets p JOIN users u ON u.id = p.user_id "
            "WHERE p.token_hash = ? AND p.expires_at > ?",
            (_token_hash(token), time.time()),
        ).fetchone()
    return _user(row)


def reset_password(path: Path, user_id: int, token: str, password_hash: str) -> bool:
    """Consume the token, set the password and end every session, all or nothing. False if the token is no longer good."""
    with connect(path) as conn, _transaction(conn):
        used = conn.execute(
            "DELETE FROM password_resets WHERE token_hash = ? AND user_id = ? AND expires_at > ?",
            (_token_hash(token), user_id, time.time()),
        ).rowcount
        if not used:
            return False
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))
        conn.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    return True


# ---------------------------------------------------------------- history
def add_history(path: Path, user_id: int, job_id: str, name: str, kind: str, created_at: float, expires_at: float) -> None:
    with connect(path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO job_history (job_id, user_id, name, kind, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, user_id, name, kind, created_at, expires_at),
        )


def list_history(path: Path, user_id: int, limit: int = 100, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    with connect(path) as conn:
        conn.execute("DELETE FROM job_history WHERE expires_at < ?", (now - HISTORY_PRUNE_AFTER,))
        rows = conn.execute(
            "SELECT job_id, name, kind, created_at, expires_at FROM job_history WHERE user_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    return [
        {"id": r["job_id"], "name": r["name"], "kind": r["kind"], "created_at": r["created_at"], "expires_at": r["expires_at"]}
        for r in rows
    ]


def delete_history(path: Path, user_id: int, job_id: str) -> bool:
    with connect(path) as conn:
        return conn.execute("DELETE FROM job_history WHERE job_id = ? AND user_id = ?", (job_id, user_id)).rowcount > 0
