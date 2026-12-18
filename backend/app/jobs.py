import json
import logging
import re
import time
import uuid
from pathlib import Path

from redis import Redis

from app.config import Settings

logger = logging.getLogger(__name__)

JOB_ID_PATTERN = r"^[0-9a-f]{32}$"
JOB_ID_RE = re.compile(JOB_ID_PATTERN)

STATUSES = frozenset({"queued", "processing", "done", "failed"})
MAX_OPTIONS_BYTES = 4096
MAX_WARNINGS = 50
MAX_TEXT_LEN = 200
DEFAULT_STEM = "converted"

_JSON_FIELDS = {"options", "warnings"}
_UPDATABLE = {"status", "progress", "error", "output", "options", "warnings"}
_FMT_RE = re.compile(r"^[a-z0-9]{1,10}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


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
    directory.mkdir()
    (directory / ".created").touch()
    return job_id, directory


def safe_stem(filename: str) -> str:
    name = str(filename).replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"[^\w\-. ]", "_", Path(name).stem).strip(" .")
    return stem[:100].strip(" .") or DEFAULT_STEM


def download_name(stem: str, dst_fmt: str) -> str:
    """Safe Content-Disposition filename: no path parts, quotes, CR/LF or control chars."""
    stem = safe_stem(_CONTROL_RE.sub("_", str(stem)).replace('"', "_"))
    ext = dst_fmt if isinstance(dst_fmt, str) and _FMT_RE.fullmatch(dst_fmt) else "bin"
    return f"{stem}.{ext}"


def _clean_text(value, limit: int = MAX_TEXT_LEN) -> str:
    return _CONTROL_RE.sub(" ", str(value))[:limit]


def _dump_options(options: dict) -> str:
    encoded = json.dumps(options)
    if len(encoded.encode("utf-8")) > MAX_OPTIONS_BYTES:
        raise ValueError("options too large")
    return encoded


def _dump_warnings(warnings: list[str]) -> str:
    return json.dumps([_clean_text(w) for w in list(warnings)[:MAX_WARNINGS]])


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
) -> None:
    _check_id(job_id)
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
            "options": _dump_options(options),
            "warnings": _dump_warnings(warnings),
            "error": "",
            "output": "",
            "created_at": repr(time.time()),
        },
    )
    pipe.expire(key, settings.job_ttl_seconds)
    pipe.execute()


def get_job(r: Redis, job_id: str, ttl_seconds: int = 3600) -> dict | None:
    """Return the job, or None if missing, expired or corrupt."""
    if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
        return None
    raw = r.hgetall(_key(job_id))
    if not raw:
        return None
    try:
        job = dict(raw)
        created = float(job.pop("created_at"))
        if time.time() - created > ttl_seconds:
            return None
        job["progress"] = int(job["progress"])
        for field in _JSON_FIELDS:
            job[field] = json.loads(job[field])
        if job["status"] not in STATUSES:
            raise ValueError("bad status")
        if not isinstance(job["options"], dict) or not isinstance(job["warnings"], list):
            raise ValueError("bad json shape")
        for field in ("src_fmt", "dst_fmt", "stem", "error", "output"):
            if not isinstance(job[field], str):
                raise ValueError("bad field")
    except (KeyError, ValueError, TypeError, AttributeError):
        logger.warning("Ignoring corrupt job record %s", job_id)
        return None
    return {
        k: job[k]
        for k in ("status", "progress", "src_fmt", "dst_fmt", "stem", "options", "warnings", "error", "output")
    }


def update_job(r: Redis, job_id: str, **fields) -> None:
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
        elif k == "progress":
            mapping[k] = max(0, min(100, int(v)))
        elif k == "output":
            v = str(v)
            if v and (v != Path(v).name or "/" in v or "\\" in v or v in {".", ".."}):
                raise ValueError("output must be a bare filename")
            mapping[k] = v
        elif k == "error":
            mapping[k] = _clean_text(v)
        else:
            mapping[k] = v
    if not mapping:
        return
    key = _key(job_id)
    if not r.exists(key):
        return  # expired: writing would recreate it without a TTL
    r.hset(key, mapping=mapping)
    if r.ttl(key) == -1:  # raced with expiry and resurrected the key without a TTL
        r.delete(key)
