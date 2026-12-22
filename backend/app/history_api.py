import logging
import shutil
import time

from fastapi import APIRouter, Depends, HTTPException, Response
from redis import Redis

from app import accounts, jobs
from app.api_common import JobId
from app.config import Settings, get_settings
from app.deps import get_redis
from app.session import current_user

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/me")


def _need_user(user):
    if user is None:
        raise HTTPException(status_code=401, detail="Please log in first.")
    return user


@router.get("/jobs")
def my_jobs(user=Depends(current_user), settings: Settings = Depends(get_settings), r: Redis = Depends(get_redis)) -> dict:
    user = _need_user(user)
    now = time.time()
    out = []
    for row in accounts.list_history(settings.accounts_db_path, user.id):
        job = jobs.get_job(r, row["id"], settings) if row["expires_at"] > now else None
        out.append({**row, "status": job["status"] if job else "expired"})
    return {"jobs": out}


@router.delete("/jobs/{job_id}", status_code=204)
def delete_my_job(
    job_id: JobId, user=Depends(current_user),
    settings: Settings = Depends(get_settings), r: Redis = Depends(get_redis),
) -> Response:
    user = _need_user(user)
    if not accounts.delete_history(settings.accounts_db_path, user.id, job_id):
        raise HTTPException(status_code=404, detail="Job not found.")
    try:
        r.delete(f"job:{job_id}")
    except Exception:  # noqa: BLE001
        log.warning("could not remove a job record")
    shutil.rmtree(jobs.job_dir(settings, job_id), ignore_errors=True)
    return Response(status_code=204)
