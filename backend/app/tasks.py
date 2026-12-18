import logging

from redis import Redis

from app import jobs, pipeline
from app.config import Settings, get_settings
from app.errors import ConversionError

log = logging.getLogger(__name__)

GENERIC_ERROR = "Conversion failed unexpectedly. Please try another file."


def _record(r: Redis, job_id: str, settings: Settings, **fields) -> None:
    """Best-effort job update: a store failure must never escape the worker."""
    try:
        jobs.update_job(r, job_id, settings=settings, **fields)
    except Exception:
        log.exception("could not update job %s", job_id)


def run_conversion(job_id: str, redis_client: Redis | None = None, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    r = redis_client or jobs.make_redis(settings)
    try:
        job = jobs.get_job(r, job_id)
        if job is None:
            return
        if job["status"] in ("done", "failed"):
            log.info("job %s already %s; ignoring", job_id, job["status"])
            return
        directory = jobs.job_dir(settings, job_id)
    except Exception:
        log.exception("could not load job")
        return

    src = directory / f"in.{job['src_fmt']}"

    def on_progress(p: int) -> None:
        _record(r, job_id, settings, progress=max(5, min(p, 95)))

    try:
        _record(r, job_id, settings, status="processing", progress=5)
        result = pipeline.convert_file(
            src, job["src_fmt"], job["dst_fmt"], directory, job["options"], on_progress=on_progress
        )
        _record(
            r, job_id, settings, status="done", progress=100, output=result.path.name, warnings=result.warnings
        )
    except ConversionError as exc:
        log.warning("conversion job %s failed: %s", job_id, exc)
        _record(r, job_id, settings, status="failed", error=str(exc))
    except Exception:
        log.exception("conversion job %s crashed", job_id)
        _record(r, job_id, settings, status="failed", error=GENERIC_ERROR)
    finally:
        try:
            src.unlink(missing_ok=True)
        except OSError:
            log.exception("could not delete input for job %s", job_id)
