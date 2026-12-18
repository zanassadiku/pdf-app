import asyncio
import json
import logging
import re
import shutil
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, StreamingResponse
from redis import Redis

from app import jobs, pipeline, registry
from app.config import Settings, get_settings
from app.deps import get_enqueue, get_redis, rate_limit
from app.formats import ALIASES, FORMATS, detect_format

log = logging.getLogger(__name__)

JobId = Annotated[str, PathParam(pattern=jobs.JOB_ID_PATTERN)]

router = APIRouter(prefix="/api")

CHUNK = 1024 * 1024

# Option allow-list: name -> parser. Unknown names are rejected; values are coerced to typed scalars.
_BITRATE_RE = re.compile(r"^\d{2,3}k$")


def _to_int(v):
    if isinstance(v, bool) or isinstance(v, (dict, list)) or v is None:
        raise ValueError
    if isinstance(v, float) and not v.is_integer():
        raise ValueError
    return int(v)


def _to_float(v):
    if isinstance(v, bool) or isinstance(v, (dict, list)) or v is None:
        raise ValueError
    f = float(v)
    if f != f or f in (float("inf"), float("-inf")):
        raise ValueError
    return f


def _to_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    if isinstance(v, str) and v.strip().lower() in ("true", "1", "yes", "on", "false", "0", "no", "off"):
        return v.strip().lower() in ("true", "1", "yes", "on")
    raise ValueError


def _to_bitrate(v):
    if isinstance(v, str) and _BITRATE_RE.fullmatch(v.strip().lower()):
        return v.strip().lower()
    raise ValueError


OPTION_PARSERS = {
    "quality": _to_int,
    "fps": _to_int,
    "width": _to_int,
    "page": _to_int,
    "dpi": _to_int,
    "scale": _to_float,
    "lossless": _to_bool,
    "bitrate": _to_bitrate,
}


def parse_options(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, RecursionError):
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


def _require_job(r: Redis, job_id: str) -> dict:
    job = jobs.get_job(r, job_id)  # validates the id with fullmatch; None for anything invalid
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
def formats() -> dict:
    return {
        "formats": {f.id: {"category": f.category, "mime": f.mime, "lossy": f.lossy} for f in FORMATS.values()},
        "targets": {fid: registry.targets_for(fid) for fid in FORMATS if registry.targets_for(fid)},
    }


@router.post("/jobs", status_code=202, dependencies=[Depends(rate_limit)])
async def create_job(
    request: Request,
    file: UploadFile,
    target: Annotated[str, Form()],
    options: Annotated[str, Form()] = "{}",
    settings: Settings = Depends(get_settings),
    r: Redis = Depends(get_redis),
    enqueue=Depends(get_enqueue),
) -> dict:
    too_large = HTTPException(status_code=413, detail=f"File is larger than the {settings.max_upload_mb} MB limit.")
    target = ALIASES.get(target.lower(), target.lower())
    if target not in FORMATS:
        raise HTTPException(status_code=400, detail="Unknown target format.")
    opts = parse_options(options)

    job_id, directory = jobs.allocate(settings)
    staging = directory / "upload.tmp"
    try:
        size = 0
        with staging.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise too_large
                out.write(chunk)
        src_fmt = detect_format(staging, file.filename or "")
        if src_fmt is None:
            raise HTTPException(status_code=415, detail="We don't recognise this file type.")
        if target not in registry.targets_for(src_fmt):
            raise HTTPException(
                status_code=400, detail=f"We can't convert {src_fmt.upper()} to {target.upper()}."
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
def job_status(job_id: JobId, r: Redis = Depends(get_redis)) -> dict:
    return _public(job_id, _require_job(r, job_id))


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: JobId, r: Redis = Depends(get_redis)) -> StreamingResponse:
    async def stream():
        last = None
        while True:
            job = jobs.get_job(r, job_id)
            if job is None:
                yield "event: gone\ndata: {}\n\n"
                return
            payload = json.dumps(_public(job_id, job))
            if payload != last:
                yield f"data: {payload}\n\n"
                last = payload
            if job["status"] in ("done", "failed"):
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@router.get("/jobs/{job_id}/download")
def job_download(
    job_id: JobId, r: Redis = Depends(get_redis), settings: Settings = Depends(get_settings)
) -> FileResponse:
    job = _require_job(r, job_id)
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
        },
    )


app = FastAPI(title="Universal Converter API")
app.include_router(router)
