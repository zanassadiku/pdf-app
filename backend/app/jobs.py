import json
import logging
import re
import time
import uuid
from pathlib import Path

import redis
from redis import Redis

from app.config import Settings

logger = logging.getLogger(__name__)

# NOTE: callers must use fullmatch() (or JOB_ID_RE.fullmatch): "$" also matches before a trailing newline.
JOB_ID_PATTERN = r"^[0-9a-f]{32}$"
JOB_ID_RE = re.compile(JOB_ID_PATTERN)

STALE_GRACE_SECONDS = 60
STALE_ERROR = "The conversion did not finish. Please try again."
STATUSES = frozenset({"queued", "processing", "done", "failed"})
MAX_OPTIONS_BYTES = 4096
MAX_WARNINGS = 50
OMITTED_WARNING = "(more warnings omitted)"
MAX_TEXT_LEN = 200
DEFAULT_STEM = "converted"

MAX_META_BYTES = 2048

_JSON_FIELDS = {"options", "warnings"}
_UPDATABLE = {"status", "progress", "error", "output", "options", "warnings", "started_at", "dst_fmt", "meta"}
_FMT_RE = re.compile(r"^[a-z0-9]{1,10}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def make_redis(settings: Settings) -> Redis:
    """Production Redis client. decode_responses=True is REQUIRED: get_job assumes str values.

    A client returning bytes makes every record look corrupt (get_job -> None, warning logged).
    """
    return redis.Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=settings.redis_timeout_seconds,
        socket_connect_timeout=settings.redis_timeout_seconds,
    )


def _key(job_id: str) -> str:
    return f"job:{job_id}"


def _check_id(job_id: str) -> None:
    if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
        raise ValueError("invalid job id")


def job_dir(settings: Settings, job_id: str) -> Path:
    _check_id(job_id)
    base = settings.data_dir.resolve()
    directory = (base / job_id).resolve()
    if directory.parent != base:
        raise ValueError("invalid job id")
    return directory


def allocate(settings: Settings) -> tuple[str, Path]:
    job_id = uuid.uuid4().hex
    directory = job_dir(settings, job_id)
    directory.parent.mkdir(parents=True, exist_ok=True)
    directory.mkdir(mode=0o700)
    (directory / ".created").touch()
    return job_id, directory


def mark_keep_until(directory: Path, expires_at: float) -> None:
    """Tell the Redis-less cleanup service when this (logged-in user's) job folder may be removed."""
    (directory / ".keep_until").write_text(repr(float(expires_at)))


def safe_stem(filename: str) -> str:
    name = str(filename).replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"[^\w\-. ]", "_", Path(name).stem).strip(" .")
    return stem[:100].strip(" .") or DEFAULT_STEM


def download_name(stem: str, dst_fmt: str) -> str:
    """Safe Content-Disposition filename: no path parts, quotes, CR/LF or control chars."""
    stem = safe_stem(_CONTROL_RE.sub("_", str(stem)).replace('"', "_"))
    ext = dst_fmt if isinstance(dst_fmt, str) and _FMT_RE.fullmatch(dst_fmt) else "bin"
    return f"{stem}.{ext}"


_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|/)[^\s'\"]*")


def _clean_text(value, limit: int = MAX_TEXT_LEN) -> str:
    return _CONTROL_RE.sub(" ", str(value))[:limit]


def clean_error(value, settings: Settings | None = None) -> str:
    """Make text safe to store/show as a job error.

    Redacts the data dir (as configured and resolved) and any absolute-path-looking token,
    strips control characters and truncates. This is a safety net only: callers should
    pass fixed strings, never str(exception).
    """
    text = str(value)
    if settings is not None:
        paths = {str(settings.data_dir), str(settings.data_dir.resolve())}
        for p in sorted(paths, key=len, reverse=True):
            for variant in {p, p.replace("\\", "/")}:
                if variant:
                    text = text.replace(variant, "[path]")
    text = _ABS_PATH_RE.sub("[path]", text)
    return _clean_text(text)


def _dump_options(options: dict, limit: int = MAX_OPTIONS_BYTES) -> str:
    encoded = json.dumps(options)
    if len(encoded.encode("utf-8")) > limit:
        raise ValueError("options too large")
    return encoded


def _dump_warnings(warnings: list[str]) -> str:
    items = [_clean_text(w) for w in list(warnings)]
    if len(items) > MAX_WARNINGS:
        items = items[:MAX_WARNINGS] + [OMITTED_WARNING]
    return json.dumps(items)


def create_job(
    r: Redis,
    settings: Settings,
    job_id: str,
    *,
    filename: str,
    src_fmt: str,
    dst_fmt: str,
    options: dict,
    warnings: list[str],
    tool: str = "",
    max_options_bytes: int = MAX_OPTIONS_BYTES,
    ttl_seconds: int | None = None,
) -> None:
    _check_id(job_id)
    ttl = settings.job_ttl_seconds if ttl_seconds is None else ttl_seconds
    for fmt in (src_fmt, dst_fmt):
        if not isinstance(fmt, str) or not _FMT_RE.fullmatch(fmt):
            raise ValueError("invalid format")
    key = _key(job_id)
    pipe = r.pipeline()
    pipe.hset(
        key,
        mapping={
            "status": "queued",
            "progress": 0,
            "src_fmt": src_fmt,
            "dst_fmt": dst_fmt,
            "stem": safe_stem(filename),
            "options": _dump_options(options, max_options_bytes),
            "warnings": _dump_warnings(warnings),
            "tool": tool,
            "meta": "{}",
            "error": "",
            "output": "",
            "expires_at": repr(time.time() + ttl),
        },
    )
    pipe.expire(key, ttl)
    pipe.execute()


def get_job(
    r: Redis, job_id: str, settings: Settings | None = None, now: float | None = None
) -> dict | None:
    """Return the job, or None if missing, expired (expires_at marker) or corrupt.

    With `settings`, a job stuck in "processing" for longer than job_timeout + 60 s (worker crashed or
    was OOM-killed, so nothing will ever update it) is reported as failed.
    """
    if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
        return None
    raw = r.hgetall(_key(job_id))
    if not raw:
        return None
    try:
        job = dict(raw)
        expires_at = float(job.pop("expires_at"))
        if time.time() > expires_at:
            return None
        job["progress"] = int(job["progress"])
        started_at = float(job["started_at"]) if job.get("started_at") else None
        job["tool"] = job.get("tool", "")
        job["meta"] = json.loads(job.get("meta") or "{}")
        for field in _JSON_FIELDS:
            job[field] = json.loads(job[field])
        if job["status"] not in STATUSES:
            raise ValueError("bad status")
        if not isinstance(job["options"], dict) or not isinstance(job["warnings"], list) or not isinstance(job["meta"], dict):
            raise ValueError("bad json shape")
        for field in ("src_fmt", "dst_fmt", "stem", "error", "output", "tool"):
            if not isinstance(job[field], str):
                raise ValueError("bad field")
    except (KeyError, ValueError, TypeError, AttributeError):
        logger.warning("Ignoring corrupt job record %s", job_id)
        return None
    result = {
        k: job[k]
        for k in ("status", "progress", "src_fmt", "dst_fmt", "stem", "options", "warnings", "error", "output", "tool", "meta")
    }
    if settings is not None and result["status"] == "processing" and started_at is not None:
        now = time.time() if now is None else now
        if now - started_at > settings.job_timeout_seconds + STALE_GRACE_SECONDS:
            result["status"] = "failed"
            result["error"] = STALE_ERROR
    return result


def update_job(r: Redis, job_id: str, *, settings: Settings | None = None, **fields) -> bool:
    """Update fields; True if updated, False if the job is missing/expired. Pass settings to redact paths in error."""
    _check_id(job_id)
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ValueError(f"unknown job fields: {sorted(unknown)}")
    if "status" in fields and fields["status"] not in STATUSES:
        raise ValueError("invalid status")
    mapping = {}
    for k, v in fields.items():
        if k == "options":
            mapping[k] = _dump_options(v)
        elif k == "warnings":
            mapping[k] = _dump_warnings(v)
        elif k == "dst_fmt":
            if not isinstance(v, str) or not _FMT_RE.fullmatch(v):
                raise ValueError("invalid format")
            mapping[k] = v
        elif k == "meta":
            if not isinstance(v, dict):
                raise ValueError("meta must be a dict")
            mapping[k] = _dump_options(v, MAX_META_BYTES)
        elif k == "progress":
            try:
                mapping[k] = max(0, min(100, int(v)))
            except (TypeError, ValueError):
                raise ValueError("progress must be an integer") from None
        elif k == "output":
            v = str(v)
            if v and (v != Path(v).name or "/" in v or "\\" in v or v in {".", ".."}):
                raise ValueError("output must be a bare filename")
            mapping[k] = v
        elif k == "started_at":
            mapping[k] = repr(float(v))
        elif k == "error":
            mapping[k] = clean_error(v, settings)
        else:
            mapping[k] = v
    key = _key(job_id)
    if not mapping:
        return bool(r.exists(key))
    if not r.exists(key):
        return False  # expired: writing would recreate it without a TTL
    r.hset(key, mapping=mapping)
    if r.ttl(key) == -1:  # raced with expiry and resurrected the key without a TTL
        r.delete(key)
        return False
    return True
