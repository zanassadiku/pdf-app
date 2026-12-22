import json
import logging
import re
import shutil
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from redis import Redis

from app import jobs
from app.api_common import CHUNK, JobId, check_capacity, remember, require_job
from app.limits import limits_for
from app.session import current_user
from app.config import Settings, get_settings
from app.deps import get_enqueue, get_redis, rate_limit
from app.quota import GuestQuota, guest_quota
from app.formats import ArchiveRejected, detect_format
import app.pdftools  # noqa: F401
from app.pdftools import options as options_mod, spec
from app.pdftools.extras import THUMB_MAX_PAGES

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

MAX_TOOL_OPTIONS_BYTES = 16384


def _display_name(filename: str) -> str:
    name = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"[^\w\-. ]", "_", name)[:100] or "file"


def _parse_options(tool: spec.ToolSpec, raw: str) -> dict:
    if len(raw.encode("utf-8", "replace")) > MAX_TOOL_OPTIONS_BYTES:
        raise HTTPException(status_code=400, detail="Those options are too large.")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(status_code=400, detail="Options must be valid JSON.") from None
    try:
        return options_mod.validate(tool.options, data)
    except options_mod.OptionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/tools")
def list_tools(settings: Settings = Depends(get_settings), user=Depends(current_user)) -> dict:
    return {
        "groups": [{"id": gid, "title": title} for gid, title in spec.GROUPS],
        "tools": [t.public() for t in spec.TOOLS.values() if not t.hidden],
        "max_mb": limits_for(user, settings).max_upload_mb,
    }


@router.post("/tools/{tool_id}", status_code=202, dependencies=[Depends(rate_limit)])
def run_tool(
    tool_id: str,
    files: list[UploadFile] | None = None,
    options: Annotated[str, Form()] = "{}",
    settings: Settings = Depends(get_settings),
    r: Redis = Depends(get_redis),
    enqueue=Depends(get_enqueue),
    user=Depends(current_user),
    quota: GuestQuota = Depends(guest_quota),
) -> dict:
    tool = spec.get(tool_id)
    if tool is None:
        raise HTTPException(status_code=404, detail="Unknown tool.")
    opts = _parse_options(tool, options)
    files = files or []
    if not tool.min_files <= len(files) <= tool.max_files:
        raise HTTPException(
            status_code=400, detail=f"This tool needs between {tool.min_files} and {tool.max_files} files."
        )
    check_capacity(r, settings)
    limits = limits_for(user, settings)

    job_id, directory = jobs.allocate(settings)
    if user is not None:
        jobs.mark_keep_until(directory, time.time() + limits.ttl_seconds)
    try:
        staging = directory / "upload.tmp"
        total = 0
        first_fmt = ""
        for index, upload in enumerate(files):
            with staging.open("wb") as out:
                while chunk := upload.file.read(CHUNK):
                    total += len(chunk)
                    if total > limits.max_upload_bytes:
                        raise HTTPException(
                            status_code=413, detail=f"Files are larger than the {limits.max_upload_mb} MB limit."
                        )
                    out.write(chunk)
            try:
                fmt = detect_format(staging, upload.filename or "")
            except ArchiveRejected:
                raise HTTPException(
                    status_code=422, detail="This file expands to an unreasonable size and was rejected."
                ) from None
            if fmt is None or not spec.accepts_format(tool.accepts, fmt):
                raise HTTPException(
                    status_code=415, detail=f"{_display_name(upload.filename)} is not a type this tool accepts."
                )
            staging.rename(directory / f"in-{index}.{fmt}")  # generated name: never user-controlled
            if index == 0:
                first_fmt = fmt
        base = tool.stem or jobs.safe_stem(files[0].filename or "")
        try:
            # ".bin" keeps safe_stem's Path.stem from eating a dot inside the stem
            jobs.create_job(
                r, settings, job_id, filename=f"{base}{tool.suffix}.bin", src_fmt=first_fmt, dst_fmt=tool.output,
                options=opts, warnings=[], tool=tool.id, max_options_bytes=MAX_TOOL_OPTIONS_BYTES,
                ttl_seconds=limits.ttl_seconds,
            )
        except ValueError:
            raise HTTPException(status_code=400, detail="Those options are too large.") from None
        try:
            enqueue(job_id)
        except Exception:
            log.exception("could not enqueue job %s", job_id)
            raise HTTPException(status_code=503, detail="Conversion service is busy. Please try again.") from None
        quota.consume()
        if user is not None:
            more = f" +{len(files) - 1} more" if len(files) > 1 else ""
            remember(settings, user, job_id, _display_name(files[0].filename), tool.title, limits.ttl_seconds, more)
    except BaseException:
        try:
            r.delete(f"job:{job_id}")  # the record may hold a password: remove it on any failure
        except Exception:
            log.exception("could not remove job record %s", job_id)
        shutil.rmtree(directory, ignore_errors=True)
        raise
    return {"job_id": job_id, "tool": tool.id, "warnings": []}


@router.get("/jobs/{job_id}/pages/{n}")
def job_page(
    job_id: JobId,
    n: Annotated[int, PathParam(ge=1, le=THUMB_MAX_PAGES)],
    r: Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    gone = HTTPException(status_code=404, detail="Page not found.")
    job = require_job(r, job_id, settings)
    if job.get("tool") != "thumbnails" or job["status"] != "done":
        raise gone
    directory = jobs.job_dir(settings, job_id).resolve()
    path = (directory / f"p-{n:04d}.png").resolve()
    if path.parent != directory or path.is_symlink() or not path.is_file():
        raise gone
    return FileResponse(
        path,
        media_type="image/png",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, max-age=600",
        },
    )
