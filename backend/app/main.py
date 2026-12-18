import asyncio
import json
import logging
import re
import shutil
import time
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, Form, HTTPException, UploadFile
from fastapi import Path as PathParam
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from redis import Redis

from app import jobs, pipeline, registry
from app.config import Settings, get_settings
from app.deps import get_enqueue, get_redis, rate_limit
from app.converters.images import MAX_DPI
from app.converters import data as data_mod, documents as documents_mod, images as images_mod, media as media_mod
from app.converters.media import MAX_GIF_FPS, MAX_GIF_WIDTH
from app.formats import ALIASES, FORMATS, ArchiveRejected, detect_format

log = logging.getLogger(__name__)

JobId = Annotated[str, PathParam(pattern=jobs.JOB_ID_PATTERN)]

router = APIRouter(prefix="/api")

CHUNK = 1024 * 1024
SSE_POLL_SECONDS = 0.5

# Option allow-list: name -> parser. Unknown names are rejected; values are coerced to typed scalars.


_INT_STR_RE = re.compile(r"[0-9]{1,9}")
_FLOAT_STR_RE = re.compile(r"[0-9]{1,9}(\.[0-9]{1,9})?")


def _to_int(v):
    if isinstance(v, str):
        if not _INT_STR_RE.fullmatch(v.strip()):  # ASCII digits only: no "1_000", no unicode digits
            raise ValueError
        return int(v)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError
    if isinstance(v, float) and not v.is_integer():
        raise ValueError
    if abs(v) > 10**9:
        raise ValueError
    return int(v)


def _to_float(v):
    if isinstance(v, str):
        if not _FLOAT_STR_RE.fullmatch(v.strip()):
            raise ValueError
        return float(v)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError
    f = float(v)
    if f != f or abs(f) > 10**9:
        raise ValueError
    return f


def _ranged(parser, low, high):
    def parse(v):
        n = parser(v)
        if not low <= n <= high:
            raise ValueError
        return n

    return parse


def _to_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    if isinstance(v, str) and v.strip().lower() in ("true", "1", "yes", "on", "false", "0", "no", "off"):
        return v.strip().lower() in ("true", "1", "yes", "on")
    raise ValueError


def _to_bitrate(v):
    if isinstance(v, str) and v.strip().lower() in media_mod._BITRATES:
        return v.strip().lower()
    raise ValueError


OPTION_PARSERS = {
    "quality": _ranged(_to_int, 1, 100),
    "fps": _ranged(_to_int, 1, MAX_GIF_FPS),
    "width": _ranged(_to_int, 16, MAX_GIF_WIDTH),
    "page": _ranged(_to_int, 1, 100_000),
    "dpi": _ranged(_to_int, 1, MAX_DPI),
    "scale": _ranged(_to_float, 1e-6, 8.0),
    "lossless": _to_bool,
    "bitrate": _to_bitrate,
}


# Which options each target format accepts, and their ranges (served by /api/formats for UIs).
OPTION_SPECS = {
    "quality": {"type": "int", "min": 1, "max": 100, "targets": ["jpg", "webp", "heic"]},
    "lossless": {"type": "bool", "targets": ["webp", "heic"]},  # heic: highest quality, not bit-exact
    "fps": {"type": "int", "min": 1, "max": MAX_GIF_FPS, "targets": ["gif"]},
    "width": {"type": "int", "min": 16, "max": MAX_GIF_WIDTH, "targets": ["gif"]},
    "dpi": {"type": "int", "min": 1, "max": MAX_DPI, "targets": ["png"], "sources": ["pdf"]},
    "page": {"type": "int", "min": 1, "max": 100_000, "targets": ["png"], "sources": ["pdf"]},
    "scale": {"type": "float", "min": 1e-6, "max": 8.0, "targets": ["png"], "sources": ["svg"]},
    "bitrate": {"type": "enum", "values": sorted(media_mod._BITRATES, key=lambda b: int(b[:-1])), "targets": ["mp3"]},
}
assert set(OPTION_SPECS) == set(OPTION_PARSERS)


def parse_options(raw: str) -> dict:
    if len(raw.encode("utf-8", "replace")) > jobs.MAX_OPTIONS_BYTES:
        raise HTTPException(status_code=400, detail="Those options are too large.")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):  # ValueError covers JSONDecodeError and huge-int conversion
        data = None
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="options must be a JSON object.")
    clean = {}
    for name, value in data.items():
        parser = OPTION_PARSERS.get(name)
        if parser is None:
            raise HTTPException(status_code=400, detail="Unsupported option.")
        try:
            clean[name] = parser(value)
        except (ValueError, TypeError, OverflowError):
            raise HTTPException(status_code=400, detail=f"Invalid value for option '{name}'.") from None
    return clean


def _public(job_id: str, job: dict) -> dict:
    body = {
        "id": job_id,
        "status": job["status"],
        "progress": job["progress"],
        "source_format": job["src_fmt"],
        "target_format": job["dst_fmt"],
        "warnings": job["warnings"],
        "error": job["error"],
    }
    if job["status"] == "done":
        body["download_url"] = f"/api/jobs/{job_id}/download"
    return body


def _require_job(r: Redis, job_id: str, settings: Settings) -> dict:
    job = jobs.get_job(r, job_id, settings)  # validates the id with fullmatch; None for anything invalid
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found or already expired.")
    return job


def _content_disposition(name: str) -> str:
    ascii_name = re.sub(r'[^\x20-\x7e]|["\\]', "_", name)
    header = f'attachment; filename="{ascii_name}"'
    if ascii_name != name:
        header += f"; filename*=UTF-8''{quote(name, safe='')}"
    return header


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/formats")
def formats(settings: Settings = Depends(get_settings)) -> dict:
    targets = {fid: registry.targets_for(fid) for fid in FORMATS if registry.targets_for(fid)}
    return {
        "formats": {f.id: {"category": f.category, "mime": f.mime, "lossy": f.lossy} for f in FORMATS.values()},
        "targets": targets,
        # Pre-upload warnings for every offered (source, target) pair: warnings[source][target] -> [text].
        "warnings": {
            src: {dst: w for dst in dsts if (w := pipeline.preview_warnings(src, dst))} for src, dsts in targets.items()
        },
        # Options accepted per option name, with the target (and, where relevant, source) formats they apply to.
        "options": OPTION_SPECS,
        # Largest accepted upload (whole MB) per source format, so the UI can refuse before uploading.
        "max_mb": {fid: _size_cap(fid, settings) // (1024 * 1024) for fid in FORMATS},
    }


@router.get("/preview")
def preview(source: str, target: str) -> dict:
    source, target = ALIASES.get(source.lower(), source.lower()), ALIASES.get(target.lower(), target.lower())
    if source not in FORMATS or target not in registry.targets_for(source):
        raise HTTPException(status_code=400, detail=f"We can't convert {source.upper()} to {target.upper()}.")
    return {"source_format": source, "target_format": target, "warnings": pipeline.preview_warnings(source, target)}


BUSY = "The service is busy right now. Please try again in a few minutes."


def _check_capacity(r: Redis, settings: Settings) -> None:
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


def _size_cap(src_fmt: str, settings: Settings) -> int:
    """Largest input accepted for this format: the converters' own cap, never above the upload limit."""
    category = FORMATS[src_fmt].category
    cap = {
        "document": documents_mod.MAX_DOC_BYTES,
        "image": images_mod.MAX_IMAGE_BYTES,
        "audio": media_mod.MAX_MEDIA_BYTES,
        "video": media_mod.MAX_MEDIA_BYTES,
        "data": data_mod.MAX_INPUT_BYTES,
    }[category]
    return min(cap, settings.max_upload_bytes)


@router.post("/jobs", status_code=202, dependencies=[Depends(rate_limit)])
def create_job(
    file: UploadFile,
    target: Annotated[str, Form()],
    options: Annotated[str, Form()] = "{}",
    settings: Settings = Depends(get_settings),
    r: Redis = Depends(get_redis),
    enqueue=Depends(get_enqueue),
) -> dict:
    target = ALIASES.get(target.lower(), target.lower())
    if target not in FORMATS:
        raise HTTPException(status_code=400, detail="Unknown target format.")
    opts = parse_options(options)
    _check_capacity(r, settings)

    job_id, directory = jobs.allocate(settings)
    staging = directory / "upload.tmp"
    try:
        size = 0
        with staging.open("wb") as out:
            while chunk := file.file.read(CHUNK):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise HTTPException(
                        status_code=413, detail=f"File is larger than the {settings.max_upload_mb} MB limit."
                    )
                out.write(chunk)
        try:
            src_fmt = detect_format(staging, file.filename or "")
        except ArchiveRejected:
            raise HTTPException(status_code=422, detail="This file expands to an unreasonable size and was rejected.") from None
        if src_fmt is None:
            raise HTTPException(status_code=415, detail="We don't recognise this file type.")
        if target not in registry.targets_for(src_fmt):
            raise HTTPException(
                status_code=400, detail=f"We can't convert {src_fmt.upper()} to {target.upper()}."
            )
        cap = _size_cap(src_fmt, settings)
        if size > cap:
            raise HTTPException(
                status_code=413, detail=f"{src_fmt.upper()} files can be at most {cap // (1024 * 1024)} MB."
            )
        staging.rename(directory / f"in.{src_fmt}")
        warnings = pipeline.preview_warnings(src_fmt, target)
        try:
            jobs.create_job(
                r, settings, job_id, filename=file.filename or "", src_fmt=src_fmt, dst_fmt=target,
                options=opts, warnings=warnings,
            )
        except ValueError:
            raise HTTPException(status_code=400, detail="Those options are too large.") from None
        try:
            enqueue(job_id)
        except Exception:
            log.exception("could not enqueue job %s", job_id)
            try:
                r.delete(f"job:{job_id}")
            except Exception:
                log.exception("could not remove job record %s", job_id)
            raise HTTPException(status_code=503, detail="Conversion service is busy. Please try again.") from None
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return {"job_id": job_id, "source_format": src_fmt, "target_format": target, "warnings": warnings}


@router.get("/jobs/{job_id}")
def job_status(job_id: JobId, r: Redis = Depends(get_redis), settings: Settings = Depends(get_settings)) -> dict:
    return _public(job_id, _require_job(r, job_id, settings))


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: JobId, r: Redis = Depends(get_redis), settings: Settings = Depends(get_settings)
) -> StreamingResponse:
    # Async generator: waiting costs no thread; only the short blocking Redis reads run in the threadpool.
    async def stream():
        last = None
        deadline = time.monotonic() + settings.sse_max_seconds
        while True:
            try:
                job = await run_in_threadpool(jobs.get_job, r, job_id, settings)
            except Exception:
                log.exception("event stream store error")
                yield "event: error\ndata: {}\n\n"
                return
            if job is None:
                yield "event: gone\ndata: {}\n\n"
                return
            payload = json.dumps(_public(job_id, job))
            if payload != last:
                yield f"data: {payload}\n\n"
                last = payload
            else:
                yield ": ping\n\n"  # keepalive; a client disconnect cancels this generator at the next await
            if job["status"] in ("done", "failed"):
                return
            if time.monotonic() >= deadline:
                yield "event: reconnect\ndata: {}\n\n"  # client should reconnect or poll GET /api/jobs/{id}
                return
            await asyncio.sleep(SSE_POLL_SECONDS)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@router.get("/jobs/{job_id}/download")
def job_download(
    job_id: JobId, r: Redis = Depends(get_redis), settings: Settings = Depends(get_settings)
) -> FileResponse:
    job = _require_job(r, job_id, settings)
    if job["status"] != "done":
        raise HTTPException(status_code=409, detail="This conversion is not finished yet.")
    directory = jobs.job_dir(settings, job_id)
    path = (directory / job["output"]).resolve()
    if not job["output"] or path.parent != directory or not path.is_file():
        raise HTTPException(status_code=410, detail="The converted file has already been deleted.")
    return FileResponse(
        path,
        media_type=FORMATS[job["dst_fmt"]].mime,
        headers={
            "Content-Disposition": _content_disposition(jobs.download_name(job["stem"], job["dst_fmt"])),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "sandbox",
        },
    )


app = FastAPI(title="Universal Converter API")
app.include_router(router)
