import logging
import re
import shutil
import time
from urllib.parse import quote

from typing import Annotated

from fastapi import HTTPException
from fastapi import Path as PathParam
from redis import Redis

from app import accounts, jobs
from app.config import Settings

JobId = Annotated[str, PathParam(pattern=jobs.JOB_ID_PATTERN)]

log = logging.getLogger(__name__)

CHUNK = 1024 * 1024
BUSY = "The service is busy right now. Please try again in a few minutes."


def check_capacity(r: Redis, settings: Settings) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        free = shutil.disk_usage(settings.data_dir).free
    except OSError:
        free = None
    if free is not None and free < settings.min_free_disk_mb * 1024 * 1024:
        log.warning("refusing upload: low disk space")
        raise HTTPException(status_code=503, detail=BUSY)
    try:
        queued = r.llen("rq:queue:conversions")
    except Exception:  # noqa: BLE001 - if Redis is down, creating the job record fails with its own error
        return
    if queued >= settings.max_queue_length:
        log.warning("refusing upload: queue is full")
        raise HTTPException(status_code=503, detail=BUSY)


def public_job(job_id: str, job: dict) -> dict:
    body = {
        "id": job_id,
        "status": job["status"],
        "progress": job["progress"],
        "source_format": job["src_fmt"],
        "target_format": job["dst_fmt"],
        "warnings": job["warnings"],
        "error": job["error"],
    }
    if job.get("tool"):
        body["tool"] = job["tool"]
    if job.get("meta"):
        body["meta"] = job["meta"]
    if job["status"] == "done":
        body["download_url"] = f"/api/jobs/{job_id}/download"
    return body


def require_job(r: Redis, job_id: str, settings: Settings) -> dict:
    job = jobs.get_job(r, job_id, settings)  # validates the id with fullmatch; None for anything invalid
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found or already expired.")
    return job


def content_disposition(name: str) -> str:
    ascii_name = re.sub(r'[^\x20-\x7e]|["\\]', "_", name)
    header = f'attachment; filename="{ascii_name}"'
    if ascii_name != name:
        header += f"; filename*=UTF-8''{quote(name, safe='')}"
    return header


def _ext(filename: str) -> str:
    """Sanitised extension of the last path component ('.csv'), or '' when absent or odd."""
    name = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    ext = name.rsplit(".", 1)[-1]
    return "." + ext if re.fullmatch(r"[A-Za-z0-9]{1,10}", ext) else ""


def remember(settings: Settings, user, job_id: str, filename: str, kind: str, ttl: int, suffix: str = "") -> None:
    """History is a convenience: a database problem must never fail a conversion.

    `suffix` (e.g. " +2 more") is appended after the filename is sanitised, so it survives."""
    now = time.time()
    try:
        accounts.add_history(
            settings.accounts_db_path, user.id, job_id, jobs.safe_stem(filename) + _ext(filename) + suffix, kind, now, now + ttl
        )
    except Exception:  # noqa: BLE001
        log.warning("could not record job history")
