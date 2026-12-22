import json
import logging
import re
import time

from redis import Redis

from app import jobs, pipeline, stats
import app.pdftools  # noqa: F401
from app.pdftools import spec
from app.config import Settings, get_settings
from app.errors import ConversionError
from app.tools import job_budget

log = logging.getLogger(__name__)

GENERIC_ERROR = "Conversion failed unexpectedly. Please try another file."
TIMEOUT_ERROR = "The conversion took too long and was stopped. Please try a smaller file."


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

    if job.get("tool"):
        return _run_tool_job(r, job_id, job, directory, settings)

    src = directory / f"in.{job['src_fmt']}"

    def on_progress(p: int) -> None:
        _record(r, job_id, settings, progress=max(5, min(p, 95)))

    try:
        _record(r, job_id, settings, status="processing", progress=5, started_at=time.time())
        # Count every uploaded file once its job starts, whether or not the conversion then succeeds.
        stats.record(settings.stats_db_path, 1, stats.input_bytes([src]))
        with job_budget(settings.job_budget_seconds):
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
    except BaseException:
        # RQ's JobTimeoutException (SIGALRM), SystemExit, KeyboardInterrupt: never leave the job looking
        # successful or stuck in "processing"; record a fixed message, then let it propagate to RQ.
        _record(r, job_id, settings, status="failed", error=TIMEOUT_ERROR)
        raise
    finally:
        try:
            src.unlink(missing_ok=True)
        except OSError:
            log.exception("could not delete input for job %s", job_id)


_EXT_RE = re.compile(r"[a-z0-9]{1,10}")


def sorted_inputs(directory) -> list:
    """Staged inputs in upload order (numeric, so in-10 sorts after in-2)."""
    return sorted(directory.glob("in-*"), key=lambda p: int(p.stem.split("-")[1]))


def _run_tool_job(r: Redis, job_id: str, job: dict, directory, settings: Settings) -> None:
    """Run a PDF tool. Options (which may hold passwords) are wiped from the store on every ending."""

    def on_progress(p: int) -> None:
        _record(r, job_id, settings, progress=max(5, min(p, 95)))

    try:
        _record(r, job_id, settings, status="processing", progress=5, started_at=time.time())
        tool = spec.get(job["tool"])
        if tool is None:
            raise RuntimeError("unknown tool")
        inputs = sorted_inputs(directory)
        stats.record(settings.stats_db_path, len(inputs), stats.input_bytes(inputs))
        with job_budget(settings.job_budget_seconds):
            result = tool.run(inputs, directory, job["options"], on_progress)
        out = result.path
        if out.is_symlink() or not out.is_file() or out.resolve().parent != directory.resolve():
            raise RuntimeError("tool produced no valid output")
        ext = out.suffix.lstrip(".").lower()
        if not _EXT_RE.fullmatch(ext):
            raise RuntimeError("tool output has no usable extension")
        meta = result.meta if isinstance(result.meta, dict) else {}
        if len(json.dumps(meta).encode("utf-8")) > jobs.MAX_META_BYTES:
            log.warning("tool job %s: result meta too large; dropping it", job_id)
            meta = {}
        try:
            jobs.update_job(
                r, job_id, settings=settings, status="done", progress=100, output=out.name,
                warnings=result.warnings, meta=meta, dst_fmt=ext, options={},
            )
        except Exception:
            log.exception("could not record done for tool job %s", job_id)
            _record(r, job_id, settings, status="failed", error=GENERIC_ERROR, options={})
    except ConversionError as exc:
        log.warning("tool job %s failed: %s", job_id, exc)
        _record(r, job_id, settings, status="failed", error=str(exc), options={})
    except Exception:
        log.exception("tool job %s crashed", job_id)
        _record(r, job_id, settings, status="failed", error=GENERIC_ERROR, options={})
    except BaseException:
        _record(r, job_id, settings, status="failed", error=TIMEOUT_ERROR, options={})
        raise
    finally:
        _record(r, job_id, settings, options={})  # no-op if already scrubbed; covers any odd exit path
        for path in directory.glob("in-*"):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.exception("could not delete input for job %s", job_id)
