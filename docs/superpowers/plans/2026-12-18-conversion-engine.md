# Conversion Engine, API and Docker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Dockerised backend that converts files between the v1 formats (documents, images, audio/video, spreadsheets/data) through an HTTP API with job queue, live progress, fidelity warnings and automatic 1-hour cleanup.

**Architecture:** A FastAPI service accepts uploads, sniffs the real file type, and enqueues an RQ job on Redis. A worker runs the job through a converter registry: each `(source, target)` pair maps to a function wrapping the best tool (Pillow, LibreOffice, Pandoc, FFmpeg, poppler, librsvg, openpyxl). The pipeline chains up to two hops when no direct route exists. A cleanup service deletes expired job folders. Everything runs from one Docker image and `docker compose up`.

**Tech Stack:** Python 3.12, FastAPI, Uvicorn, RQ + Redis, pydantic-settings, Pillow + pillow-heif, img2pdf, openpyxl, xmltodict; system tools: FFmpeg, Pandoc, LibreOffice, poppler-utils, librsvg2-bin; pytest, httpx, fakeredis; Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-18-universal-converter-design.md`

## Global Constraints

- Uploads and results are deleted automatically **1 hour** after job creation (`CONVERTER_JOB_TTL_SECONDS`, default 3600). The input file is also deleted as soon as the job finishes.
- No accounts. Free to use. Self-hosted with `docker compose up`.
- v1 formats: PDF, DOCX, ODT, TXT, HTML, MD, EPUB; PNG, JPG, WebP, HEIC, SVG, TIFF, GIF; MP3, WAV, FLAC, MP4, MKV, MOV, GIF (video to gif); XLSX, CSV, ODS, JSON, XML.
- Lossless output by default where the target allows it (PNG, FLAC, WAV, TIFF, lossless WebP/HEIC, ODF). Quality options only matter for lossy targets (JPG, MP3, MP4 re-encode).
- Preserve metadata (EXIF, ID3, container metadata) when the target supports it.
- When a conversion loses information, the job response carries a human-readable warning.
- File type is detected from content (magic bytes), never from the extension alone.
- Uploaded names are never used on disk. Files live under random 32-hex job ids; the original name stem is sanitised and used only for the download name.
- Max upload size and tool timeout come from env vars (`CONVERTER_MAX_UPLOAD_MB`, default 200; `CONVERTER_TOOL_TIMEOUT_SECONDS`, default 300).
- Workers run as a non-root user, with CPU and memory limits, on a Docker network with **no outbound access**.
- Per-IP rate limit on job creation (`CONVERTER_RATE_LIMIT_PER_MINUTE`, default 30).
- API: `POST /api/jobs`, `GET /api/jobs/{id}`, `GET /api/jobs/{id}/events` (SSE), `GET /api/jobs/{id}/download`, `GET /api/formats`, `GET /api/health`.
- Out of scope for this plan: the web UI/PWA (next plan), native wrappers, accounts, batch/zip upload.

## File Structure

```
backend/
  requirements.txt            runtime deps
  requirements-dev.txt        test deps
  pytest.ini
  Dockerfile                  stages: runtime, test
  .dockerignore
  app/
    __init__.py
    errors.py                 ConversionError
    config.py                 Settings, get_settings
    formats.py                Format table, aliases, detect_format
    registry.py               route decorator, find_path, targets_for
    fidelity.py               static fidelity warnings
    pipeline.py               convert_file (chains hops), preview_warnings
    tools.py                  run() subprocess wrapper, soffice_convert()
    converters/
      __init__.py             imports all converter modules (registration)
      data.py                 csv/json/xml/xlsx/ods
      documents.py            pandoc + LibreOffice + pdftotext routes
      images.py               Pillow raster, svg, image<->pdf
      media.py                FFmpeg audio/video routes
    jobs.py                   job ids, job dirs, Redis job records
    tasks.py                  run_conversion (RQ entrypoint)
    deps.py                   FastAPI dependencies (redis, enqueue, rate limit)
    main.py                   FastAPI app + endpoints
    cleanup.py                purge_expired + loop
  tests/
    __init__.py
    conftest.py               fixtures
    helpers.py                needs(), probe(), make_image()
    test_*.py
docker-compose.yml
README.md
.gitignore
.github/workflows/ci.yml
```

**Testing note:** tests that need a system tool (LibreOffice, Pandoc, FFmpeg, poppler, librsvg) use `@needs("<binary>")` and are **skipped** when the tool is missing. On a plain Windows/Mac dev machine only the pure-Python tests run. The full suite runs inside Docker (Task 12) with nothing skipped.

---

### Task 1: Project scaffold and settings

**Files:**
- Create: `.gitignore`, `backend/requirements.txt`, `backend/requirements-dev.txt`, `backend/pytest.ini`
- Create: `backend/app/__init__.py`, `backend/app/errors.py`, `backend/app/config.py`
- Create: `backend/tests/__init__.py`, `backend/tests/test_config.py`

**Interfaces:**
- Produces: `app.errors.ConversionError(Exception)`; `app.config.Settings` with fields `redis_url: str`, `data_dir: Path`, `max_upload_mb: int`, `job_ttl_seconds: int`, `tool_timeout_seconds: int`, `rate_limit_per_minute: int`, property `max_upload_bytes: int`; `app.config.get_settings() -> Settings` (cached).

- [ ] **Step 1: Create the scaffold files**

`.gitignore`:
```
__pycache__/
*.pyc
.venv/
.pytest_cache/
node_modules/
/data/
.env
```

`backend/requirements.txt`:
```
fastapi>=0.115
uvicorn[standard]>=0.30
python-multipart>=0.0.9
pydantic-settings>=2.4
redis>=5.0
rq>=1.16
pillow>=10.4
pillow-heif>=0.18
img2pdf>=0.5
openpyxl>=3.1
xmltodict>=0.13
```

`backend/requirements-dev.txt`:
```
-r requirements.txt
pytest>=8.0
httpx>=0.27
fakeredis>=2.23
```

`backend/pytest.ini`:
```
[pytest]
pythonpath = .
testpaths = tests
```

`backend/app/__init__.py` and `backend/tests/__init__.py`: empty files.

`backend/app/errors.py`:
```python
class ConversionError(Exception):
    """A conversion failed in a way the user can be told about."""
```

- [ ] **Step 2: Create a virtualenv and install dependencies**

PowerShell:
```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```
POSIX:
```bash
cd backend && python -m venv .venv && . .venv/bin/activate && python -m pip install -r requirements-dev.txt
```
Expected: installs without errors.

- [ ] **Step 3: Write the failing test**

`backend/tests/test_config.py`:
```python
from app.config import Settings


def test_defaults(monkeypatch):
    for name in ("MAX_UPLOAD_MB", "JOB_TTL_SECONDS", "TOOL_TIMEOUT_SECONDS", "RATE_LIMIT_PER_MINUTE"):
        monkeypatch.delenv(f"CONVERTER_{name}", raising=False)
    s = Settings()
    assert s.max_upload_mb == 200
    assert s.job_ttl_seconds == 3600
    assert s.tool_timeout_seconds == 300
    assert s.rate_limit_per_minute == 30


def test_env_override(monkeypatch):
    monkeypatch.setenv("CONVERTER_MAX_UPLOAD_MB", "5")
    assert Settings().max_upload_bytes == 5 * 1024 * 1024
```

- [ ] **Step 4: Run test to verify it fails**

Run (from `backend/`): `python -m pytest tests/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.config'`

- [ ] **Step 5: Write the implementation**

`backend/app/config.py`:
```python
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CONVERTER_")

    redis_url: str = "redis://localhost:6379/0"
    data_dir: Path = Path("/data")
    max_upload_mb: int = 200
    job_ttl_seconds: int = 3600
    tool_timeout_seconds: int = 300
    rate_limit_per_minute: int = 30

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

- [ ] **Step 6: Run test to verify it passes**

Run: `python -m pytest tests/test_config.py -v`
Expected: 2 passed

- [ ] **Step 7: Commit**

```bash
git add .gitignore backend
git commit -m "feat: scaffold backend with settings"
```

---

### Task 2: Format table and content sniffing

**Files:**
- Create: `backend/app/formats.py`
- Test: `backend/tests/test_formats.py`

**Interfaces:**
- Produces: `app.formats.Format` (frozen dataclass: `id: str`, `category: str`, `mime: str`, `lossy: bool`); `app.formats.FORMATS: dict[str, Format]`; `app.formats.ALIASES: dict[str, str]`; `app.formats.detect_format(path: Path, filename: str) -> str | None` (returns a format id or `None`).

- [ ] **Step 1: Write the failing test**

`backend/tests/test_formats.py`:
```python
import zipfile

import pytest

from app.formats import FORMATS, detect_format

PAD = b"\x00" * 64


def _write(tmp_path, name, data):
    p = tmp_path / "upload.tmp"
    p.write_bytes(data)
    return p, name


@pytest.mark.parametrize(
    "data,filename,expected",
    [
        (b"%PDF-1.7\n" + PAD, "x.pdf", "pdf"),
        (b"\x89PNG\r\n\x1a\n" + PAD, "x.png", "png"),
        (b"\xff\xd8\xff\xe0" + PAD, "x.jpeg", "jpg"),
        (b"GIF89a" + PAD, "x.gif", "gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 " + PAD, "x.webp", "webp"),
        (b"RIFF\x00\x00\x00\x00WAVEfmt " + PAD, "x.wav", "wav"),
        (b"II*\x00" + PAD, "x.tif", "tiff"),
        (b"fLaC" + PAD, "x.flac", "flac"),
        (b"ID3\x03" + PAD, "x.mp3", "mp3"),
        (b"\x1a\x45\xdf\xa3" + PAD, "x.mkv", "mkv"),
        (b"\x00\x00\x00\x18ftypheic" + PAD, "x.heic", "heic"),
        (b"\x00\x00\x00\x14ftypqt  " + PAD, "x.mov", "mov"),
        (b"\x00\x00\x00\x18ftypisom" + PAD, "x.mp4", "mp4"),
        (b"a,b\n1,2\n", "x.csv", "csv"),
        (b'{"a": 1}', "x.json", "json"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "x.svg", "svg"),
        (b"# Title\n", "notes.markdown", "md"),
    ],
)
def test_detects_by_content(tmp_path, data, filename, expected):
    path, name = _write(tmp_path, filename, data)
    assert detect_format(path, name) == expected


def test_content_wins_over_extension(tmp_path):
    path, name = _write(tmp_path, "photo.jpg", b"\x89PNG\r\n\x1a\n" + PAD)
    assert detect_format(path, name) == "png"


def test_mov_extension_disambiguates_isobmff(tmp_path):
    path, name = _write(tmp_path, "clip.mov", b"\x00\x00\x00\x18ftypisom" + PAD)
    assert detect_format(path, name) == "mov"


def test_zip_containers_detected_by_inner_files(tmp_path):
    cases = {
        "docx": {"word/document.xml": "<w/>"},
        "xlsx": {"xl/workbook.xml": "<w/>"},
        "odt": {"mimetype": "application/vnd.oasis.opendocument.text"},
        "ods": {"mimetype": "application/vnd.oasis.opendocument.spreadsheet"},
        "epub": {"mimetype": "application/epub+zip"},
    }
    for fmt, members in cases.items():
        p = tmp_path / f"{fmt}.zip"
        with zipfile.ZipFile(p, "w") as z:
            for n, c in members.items():
                z.writestr(n, c)
        assert detect_format(p, "whatever.bin") == fmt


def test_unknown_inputs_rejected(tmp_path):
    p, n = _write(tmp_path, "x.csv", b"\xff\xfe\x00\x01\x80\x81garbage")
    assert detect_format(p, n) is None  # not valid UTF-8 text
    p, n = _write(tmp_path, "x.bin", b"just text")
    assert detect_format(p, n) is None  # unknown extension
    p2 = tmp_path / "plain.zip"
    with zipfile.ZipFile(p2, "w") as z:
        z.writestr("hello.txt", "hi")
    assert detect_format(p2, "plain.zip") is None  # a zip that is not an office file


def test_every_format_has_mime_and_category():
    assert all(f.mime and f.category for f in FORMATS.values())
    assert FORMATS["jpg"].lossy and not FORMATS["png"].lossy
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_formats.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.formats'`

- [ ] **Step 3: Write the implementation**

`backend/app/formats.py`:
```python
import codecs
import zipfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Format:
    id: str
    category: str
    mime: str
    lossy: bool = False


_FORMAT_LIST = [
    Format("pdf", "document", "application/pdf"),
    Format("docx", "document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    Format("odt", "document", "application/vnd.oasis.opendocument.text"),
    Format("txt", "document", "text/plain"),
    Format("html", "document", "text/html"),
    Format("md", "document", "text/markdown"),
    Format("epub", "document", "application/epub+zip"),
    Format("png", "image", "image/png"),
    Format("jpg", "image", "image/jpeg", lossy=True),
    Format("webp", "image", "image/webp"),
    Format("heic", "image", "image/heic"),
    Format("svg", "image", "image/svg+xml"),
    Format("tiff", "image", "image/tiff"),
    Format("gif", "image", "image/gif", lossy=True),
    Format("mp3", "audio", "audio/mpeg", lossy=True),
    Format("wav", "audio", "audio/wav"),
    Format("flac", "audio", "audio/flac"),
    Format("mp4", "video", "video/mp4", lossy=True),
    Format("mkv", "video", "video/x-matroska", lossy=True),
    Format("mov", "video", "video/quicktime", lossy=True),
    Format("xlsx", "data", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    Format("csv", "data", "text/csv"),
    Format("ods", "data", "application/vnd.oasis.opendocument.spreadsheet"),
    Format("json", "data", "application/json"),
    Format("xml", "data", "application/xml"),
]

FORMATS: dict[str, Format] = {f.id: f for f in _FORMAT_LIST}

ALIASES = {"jpeg": "jpg", "tif": "tiff", "htm": "html", "markdown": "md", "heif": "heic"}

TEXT_FORMATS = {"txt", "html", "md", "csv", "json", "xml", "svg"}
_HEIC_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1", b"hevc"}


def _sniff_binary(head: bytes) -> str | None:
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head.startswith(b"fLaC"):
        return "flac"
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "mp3"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "mkv"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _HEIC_BRANDS:
            return "heic"
        if brand == b"qt  ":
            return "mov"
        return "mp4"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    return None


def _zip_format(path: Path) -> str | None:
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            mimetype = z.read("mimetype").decode("ascii", "ignore").strip() if "mimetype" in names else ""
    except (zipfile.BadZipFile, OSError):
        return None
    if "word/document.xml" in names:
        return "docx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    return {
        "application/vnd.oasis.opendocument.text": "odt",
        "application/vnd.oasis.opendocument.spreadsheet": "ods",
        "application/epub+zip": "epub",
    }.get(mimetype)


def _is_utf8_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        codecs.getincrementaldecoder("utf-8-sig")().decode(head, final=False)
    except UnicodeDecodeError:
        return False
    return True


def detect_format(path: Path, filename: str) -> str | None:
    """Return the format id of the file at `path`, judged by its content."""
    with path.open("rb") as f:
        head = f.read(65536)
    ext = Path(filename).suffix.lower().lstrip(".")
    ext = ALIASES.get(ext, ext)

    sniffed = _sniff_binary(head)
    if sniffed == "zip":
        return _zip_format(path)
    if sniffed == "mp4" and ext == "mov":
        return "mov"
    if sniffed:
        return sniffed
    if ext in TEXT_FORMATS and _is_utf8_text(head):
        return ext
    return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_formats.py -v`
Expected: all passed

- [ ] **Step 5: Commit**

```bash
git add backend/app/formats.py backend/tests/test_formats.py
git commit -m "feat: format table with content-based detection"
```

---

### Task 3: Converter registry, fidelity warnings and pipeline

**Files:**
- Create: `backend/app/registry.py`, `backend/app/fidelity.py`, `backend/app/pipeline.py`, `backend/app/converters/__init__.py`
- Test: `backend/tests/test_registry.py`, `backend/tests/test_fidelity.py`, `backend/tests/test_pipeline.py`

**Interfaces:**
- Consumes: `app.formats.FORMATS`, `app.errors.ConversionError`.
- Produces:
  - `app.registry.ConvertFn = Callable[[Path, Path, dict], list[str]]` (reads `src`, writes `dst`, takes user options, returns extra warnings).
  - `app.registry.route(src: str, dst: str)` decorator that registers a `ConvertFn`.
  - `app.registry.direct(src, dst) -> ConvertFn | None`
  - `app.registry.find_path(src, dst, max_hops=2) -> list[str] | None` (format ids from `src` to `dst`, shortest first).
  - `app.registry.targets_for(src, max_hops=2) -> list[str]` (sorted reachable formats, excluding `src`).
  - `app.fidelity.static_warnings(src, dst) -> list[str]`; `app.fidelity.path_warnings(path: list[str]) -> list[str]`.
  - `app.pipeline.ConversionResult(path: Path, warnings: list[str])`; `app.pipeline.convert_file(src: Path, src_fmt: str, dst_fmt: str, out_dir: Path, options: dict | None = None, on_progress: Callable[[int], None] | None = None) -> ConversionResult` (final file is `out_dir / f"out.{dst_fmt}"`); `app.pipeline.preview_warnings(src_fmt, dst_fmt) -> list[str]`.
  - `app/converters/__init__.py` imports the converter modules so their routes register. It is empty of imports at this task and gains one import per later task.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_registry.py`:
```python
from app import registry


def noop(src, dst, options):
    return []


def test_prefers_direct_route(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("a", "c"): noop, ("a", "b"): noop, ("b", "c"): noop})
    assert registry.find_path("a", "c") == ["a", "c"]


def test_chains_through_intermediate(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("a", "b"): noop, ("b", "c"): noop})
    assert registry.find_path("a", "c") == ["a", "b", "c"]


def test_limits_hops(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("a", "b"): noop, ("b", "c"): noop, ("c", "d"): noop})
    assert registry.find_path("a", "d") is None
    assert registry.find_path("a", "d", max_hops=3) == ["a", "b", "c", "d"]


def test_targets_for_includes_chained_and_excludes_self(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("a", "b"): noop, ("b", "c"): noop, ("b", "a"): noop})
    assert registry.targets_for("a") == ["b", "c"]


def test_route_decorator_registers(monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {})

    @registry.route("x", "y")
    def fn(src, dst, options):
        return []

    assert registry.direct("x", "y") is fn
    assert registry.direct("y", "x") is None
```

`backend/tests/test_fidelity.py`:
```python
from app.fidelity import path_warnings, static_warnings


def test_png_to_jpg_warns_lossy_and_transparency():
    text = " ".join(static_warnings("png", "jpg"))
    assert "lossy" in text and "white" in text


def test_lossy_to_lossy_warns_reencode():
    assert any("re-encodes" in w for w in static_warnings("jpg", "gif"))


def test_spreadsheet_to_csv_warns_first_sheet():
    assert any("first sheet" in w for w in static_warnings("xlsx", "csv"))


def test_lossless_pair_has_no_warnings():
    assert static_warnings("docx", "odt") == []
    assert static_warnings("flac", "wav") == []


def test_path_warnings_dedupes_and_merges():
    warnings = path_warnings(["docx", "pdf", "txt"])
    assert any("Plain text" in w for w in warnings)
    assert len(warnings) == len(set(warnings))
```

`backend/tests/test_pipeline.py`:
```python
import pytest

from app import pipeline, registry
from app.errors import ConversionError


def _writer(text, warn=None):
    def fn(src, dst, options):
        dst.write_text(text)
        return [warn] if warn else []

    return fn


def test_chains_hops_reports_progress_and_cleans_up(tmp_path, monkeypatch):
    monkeypatch.setattr(
        registry,
        "_ROUTES",
        {("csv", "json"): _writer("mid"), ("json", "xml"): _writer("final", "from second hop")},
    )
    src = tmp_path / "in.csv"
    src.write_text("a,b")
    progress = []
    result = pipeline.convert_file(src, "csv", "xml", tmp_path, {}, progress.append)
    assert result.path == tmp_path / "out.xml"
    assert result.path.read_text() == "final"
    assert "from second hop" in result.warnings
    assert progress == [50, 100]
    assert not (tmp_path / "work").exists()


def test_no_route_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {})
    with pytest.raises(ConversionError, match="can't convert"):
        pipeline.convert_file(tmp_path / "in.csv", "csv", "png", tmp_path)


def test_missing_output_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("csv", "json"): lambda s, d, o: []})
    with pytest.raises(ConversionError, match="no output"):
        pipeline.convert_file(tmp_path / "in.csv", "csv", "json", tmp_path)


def test_bad_option_becomes_conversion_error(tmp_path, monkeypatch):
    def fn(src, dst, options):
        int(options["page"])
        return []

    monkeypatch.setattr(registry, "_ROUTES", {("csv", "json"): fn})
    with pytest.raises(ConversionError, match="Could not convert"):
        pipeline.convert_file(tmp_path / "in.csv", "csv", "json", tmp_path, {"page": "abc"})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_registry.py tests/test_fidelity.py tests/test_pipeline.py -v`
Expected: FAIL with `ModuleNotFoundError` for `app.registry` / `app.fidelity` / `app.pipeline`

- [ ] **Step 3: Write the implementation**

`backend/app/registry.py`:
```python
from collections import deque
from collections.abc import Callable
from pathlib import Path

ConvertFn = Callable[[Path, Path, dict], list[str]]

MAX_HOPS = 2
_ROUTES: dict[tuple[str, str], ConvertFn] = {}


def route(src: str, dst: str) -> Callable[[ConvertFn], ConvertFn]:
    def decorator(fn: ConvertFn) -> ConvertFn:
        _ROUTES[(src, dst)] = fn
        return fn

    return decorator


def direct(src: str, dst: str) -> ConvertFn | None:
    return _ROUTES.get((src, dst))


def _adjacency() -> dict[str, list[str]]:
    adj: dict[str, list[str]] = {}
    for a, b in _ROUTES:
        adj.setdefault(a, []).append(b)
    return adj


def find_path(src: str, dst: str, max_hops: int = MAX_HOPS) -> list[str] | None:
    if src == dst:
        return None
    adj = _adjacency()
    queue = deque([[src]])
    while queue:
        path = queue.popleft()
        if len(path) - 1 >= max_hops:
            continue
        for nxt in adj.get(path[-1], []):
            if nxt in path:
                continue
            if nxt == dst:
                return path + [nxt]
            queue.append(path + [nxt])
    return None


def targets_for(src: str, max_hops: int = MAX_HOPS) -> list[str]:
    adj = _adjacency()
    seen = {src}
    frontier = [src]
    for _ in range(max_hops):
        nxt_frontier = []
        for node in frontier:
            for nxt in adj.get(node, []):
                if nxt not in seen:
                    seen.add(nxt)
                    nxt_frontier.append(nxt)
        frontier = nxt_frontier
    return sorted(seen - {src})
```

`backend/app/fidelity.py`:
```python
from app.formats import FORMATS

_RASTER = {"png", "jpg", "webp", "tiff", "gif", "heic"}
_VIDEO = {"mp4", "mkv", "mov"}
_AUDIO = {"mp3", "wav", "flac"}


def static_warnings(src: str, dst: str) -> list[str]:
    s, d = FORMATS[src], FORMATS[dst]
    out: list[str] = []
    if s.lossy and d.lossy:
        out.append(
            f"{src.upper()} is already compressed; saving as {dst.upper()} re-encodes it and may reduce quality further."
        )
    elif d.lossy:
        out.append(f"{dst.upper()} is a lossy format, so some quality is traded for a smaller file.")
    if dst == "jpg" and src in _RASTER - {"jpg"}:
        out.append("JPG has no transparency; transparent areas become white.")
    if src == "svg" and dst in _RASTER:
        out.append("The vector drawing becomes pixels and will blur if enlarged.")
    if dst == "svg" and src in _RASTER:
        out.append("The picture is embedded inside the SVG as pixels; it is not traced into vector shapes.")
    if dst == "txt" and src != "txt":
        out.append("Plain text keeps only the words; formatting, images and layout are dropped.")
    if src == "pdf" and dst in {"docx", "odt"}:
        out.append("Turning a PDF into an editable document is approximate; layout may shift.")
    if src in {"docx", "odt", "epub", "html"} and dst == "md":
        out.append("Markdown cannot represent every layout feature; complex tables and styles are simplified.")
    if src in {"docx", "odt", "epub"} and dst in {"md", "txt", "html"}:
        out.append("Images inside the original document are not carried over.")
    if src in {"xlsx", "ods"} and dst == "csv":
        out.append("CSV holds one sheet of plain values: only the first sheet is kept, formulas become values and formatting is dropped.")
    if dst == "gif" and src in _VIDEO:
        out.append("GIF has no audio and at most 256 colors per frame.")
    if src in _VIDEO and dst in _AUDIO:
        out.append("Only the audio track is kept.")
    return out


def path_warnings(path: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for a, b in zip(path, path[1:]):
        for w in static_warnings(a, b):
            seen.setdefault(w)
    return list(seen)
```

`backend/app/pipeline.py`:
```python
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app import converters  # noqa: F401  (registers all routes)
from app import registry
from app.errors import ConversionError
from app.fidelity import path_warnings


@dataclass
class ConversionResult:
    path: Path
    warnings: list[str]


def preview_warnings(src_fmt: str, dst_fmt: str) -> list[str]:
    path = registry.find_path(src_fmt, dst_fmt)
    return path_warnings(path) if path else []


def convert_file(
    src: Path,
    src_fmt: str,
    dst_fmt: str,
    out_dir: Path,
    options: dict | None = None,
    on_progress: Callable[[int], None] | None = None,
) -> ConversionResult:
    path = registry.find_path(src_fmt, dst_fmt)
    if path is None:
        raise ConversionError(f"We can't convert {src_fmt.upper()} to {dst_fmt.upper()} yet.")

    options = options or {}
    warnings = path_warnings(path)
    hops = len(path) - 1
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    current = src
    try:
        for i, (a, b) in enumerate(zip(path, path[1:])):
            target = out_dir / f"out.{b}" if i == hops - 1 else work / f"step{i}.{b}"
            fn = registry.direct(a, b)
            try:
                warnings.extend(fn(current, target, options))
            except ConversionError:
                raise
            except (ValueError, TypeError, KeyError, OSError) as exc:
                raise ConversionError(f"Could not convert this file: {exc}") from exc
            if not target.exists():
                raise ConversionError("The converter produced no output.")
            current = target
            if on_progress:
                on_progress(int(100 * (i + 1) / hops))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return ConversionResult(current, list(dict.fromkeys(warnings)))
```

`backend/app/converters/__init__.py`:
```python
# Each converter module registers its routes on import. Modules are added to
# this file as they are written (see tasks 4-7).
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_registry.py tests/test_fidelity.py tests/test_pipeline.py -v`
Expected: all passed

- [ ] **Step 5: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat: converter registry, fidelity warnings and pipeline"
```

---

### Task 4: Tool runner and data converters

**Files:**
- Create: `backend/app/tools.py`, `backend/app/converters/data.py`, `backend/tests/helpers.py`
- Modify: `backend/app/converters/__init__.py`
- Test: `backend/tests/test_tools.py`, `backend/tests/test_data.py`

**Interfaces:**
- Consumes: `app.registry.route`, `app.errors.ConversionError`, `app.config.get_settings`.
- Produces:
  - `app.tools.run(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess` (raises `ConversionError` on missing tool, timeout or non-zero exit).
  - `app.tools.soffice_convert(src: Path, dst: Path, infilter: str | None = None, filter_name: str | None = None) -> None` (converts with headless LibreOffice to the extension of `dst`).
  - `tests/helpers.py`: `needs(tool: str)` skip marker, `probe(path) -> dict` (ffprobe JSON), `make_image(path, mode="RGB", size=(32, 24)) -> Path`.
  - Routes: csv↔json, csv↔xlsx (xlsx→csv only; csv→xlsx too), xlsx↔ods, xml↔json. Chains give the rest (ods↔csv, json↔xlsx, xml↔csv).

- [ ] **Step 1: Write the failing tests**

`backend/tests/helpers.py`:
```python
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image


def needs(tool: str):
    return pytest.mark.skipif(shutil.which(tool) is None, reason=f"{tool} is not installed")


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def make_image(path: Path, mode: str = "RGB", size=(32, 24)) -> Path:
    im = Image.new(mode, size)
    px = im.load()
    for x in range(size[0]):
        for y in range(size[1]):
            rgb = (x * 8 % 256, y * 10 % 256, (x + y) * 5 % 256)
            px[x, y] = rgb if mode == "RGB" else rgb + (128 if x % 2 else 255,)
    im.save(path)
    return path
```

`backend/tests/test_tools.py`:
```python
import sys

import pytest

from app import tools
from app.errors import ConversionError


def test_run_returns_output():
    p = tools.run([sys.executable, "-c", "print('hi')"])
    assert p.stdout.strip() == "hi"


def test_run_nonzero_exit_raises():
    with pytest.raises(ConversionError, match="failed"):
        tools.run([sys.executable, "-c", "import sys; sys.stderr.write('boom'); sys.exit(2)"])


def test_run_missing_tool_raises():
    with pytest.raises(ConversionError, match="not installed"):
        tools.run(["definitely-not-a-real-tool-xyz"])


def test_run_timeout_raises():
    with pytest.raises(ConversionError, match="timed out"):
        tools.run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1)
```

`backend/tests/test_data.py`:
```python
import csv
import json

import pytest

import app.converters  # noqa: F401
from app import pipeline, registry
from app.errors import ConversionError
from tests.helpers import needs


def convert(tmp_path, src_name, content, src_fmt, dst_fmt, options=None):
    src = tmp_path / src_name
    src.write_text(content, encoding="utf-8") if isinstance(content, str) else src.write_bytes(content)
    out = tmp_path / f"job_{dst_fmt}"
    out.mkdir(exist_ok=True)
    return pipeline.convert_file(src, src_fmt, dst_fmt, out, options)


def test_csv_to_json(tmp_path):
    r = convert(tmp_path, "in.csv", "name,age\nAda,36\nLin,29\n", "csv", "json")
    assert json.loads(r.path.read_text(encoding="utf-8")) == [
        {"name": "Ada", "age": "36"},
        {"name": "Lin", "age": "29"},
    ]


def test_json_to_csv_with_nested_value_warns(tmp_path):
    r = convert(tmp_path, "in.json", '[{"a": 1, "b": {"x": 2}}, {"a": 3, "c": "z"}]', "json", "csv")
    rows = list(csv.DictReader(r.path.open(encoding="utf-8")))
    assert rows[0]["a"] == "1" and rows[0]["b"] == '{"x": 2}'
    assert rows[1]["c"] == "z"
    assert any("Nested" in w for w in r.warnings)


def test_json_that_is_not_a_table_is_rejected(tmp_path):
    with pytest.raises(ConversionError, match="list of objects"):
        convert(tmp_path, "in.json", "[1, 2, 3]", "json", "csv")


def test_invalid_json_is_rejected(tmp_path):
    with pytest.raises(ConversionError, match="Invalid JSON"):
        convert(tmp_path, "in.json", "{nope", "json", "csv")


def test_csv_xlsx_csv_roundtrip_keeps_leading_zeros(tmp_path):
    original = "id,city\n007,Tirana\n010,Prishtina\n"
    xlsx = convert(tmp_path, "in.csv", original, "csv", "xlsx")
    back = pipeline.convert_file(xlsx.path, "xlsx", "csv", tmp_path / "job_csv")
    assert back.path.read_text(encoding="utf-8").replace("\r\n", "\n") == original


def test_xlsx_with_two_sheets_warns(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    wb.active.append(["a"])
    wb.create_sheet("Second").append(["b"])
    src = tmp_path / "in.xlsx"
    wb.save(src)
    out = tmp_path / "o"
    out.mkdir()
    r = pipeline.convert_file(src, "xlsx", "csv", out)
    assert any("2 sheets" in w for w in r.warnings)


def test_xml_json_xml_roundtrip(tmp_path):
    xml = '<root><item id="1">A</item><item id="2">B</item></root>'
    j = convert(tmp_path, "in.xml", xml, "xml", "json")
    back = pipeline.convert_file(j.path, "json", "xml", tmp_path / "job_xml")
    assert registry.direct("xml", "json") is not None
    assert 'id="1"' in back.path.read_text(encoding="utf-8") and ">B<" in back.path.read_text(encoding="utf-8")


def test_json_list_to_xml_wraps_in_root(tmp_path):
    r = convert(tmp_path, "in.json", "[1, 2]", "json", "xml")
    assert "<root>" in r.path.read_text(encoding="utf-8")
    assert any("root" in w for w in r.warnings)


def test_json_to_xlsx_chains_through_csv(tmp_path):
    r = convert(tmp_path, "in.json", '[{"a": 1}]', "json", "xlsx")
    assert r.path.suffix == ".xlsx" and r.path.stat().st_size > 0


@needs("soffice")
def test_xlsx_to_ods_and_back(tmp_path):
    x = convert(tmp_path, "in.csv", "a,b\n1,2\n", "csv", "xlsx")
    ods = pipeline.convert_file(x.path, "xlsx", "ods", tmp_path / "job_ods")
    assert ods.path.read_bytes()[:2] == b"PK"
    back = pipeline.convert_file(ods.path, "ods", "xlsx", tmp_path / "job_x2")
    assert back.path.read_bytes()[:2] == b"PK"
```
(`pipeline.convert_file` creates `out_dir/work` with `parents=True`, so the output folders used in these tests need no separate `mkdir`.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_tools.py tests/test_data.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.tools'`

- [ ] **Step 3: Write the implementation**

`backend/app/tools.py`:
```python
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import get_settings
from app.errors import ConversionError


def run(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    timeout = timeout or get_settings().tool_timeout_seconds
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ConversionError(f"{cmd[0]} timed out after {timeout}s") from exc
    except FileNotFoundError as exc:
        raise ConversionError(f"{cmd[0]} is not installed on this server") from exc
    if proc.returncode != 0:
        raise ConversionError(f"{cmd[0]} failed: {proc.stderr.strip()[-500:]}")
    return proc


def soffice_convert(
    src: Path,
    dst: Path,
    infilter: str | None = None,
    filter_name: str | None = None,
) -> None:
    """Convert `src` to the type given by `dst`'s extension using headless LibreOffice."""
    profile = Path(tempfile.mkdtemp(prefix="lo-profile-"))
    outdir = Path(tempfile.mkdtemp(prefix="lo-out-"))
    try:
        target = dst.suffix.lstrip(".") + (f":{filter_name}" if filter_name else "")
        cmd = ["soffice", "--headless", "--norestore", f"-env:UserInstallation={profile.as_uri()}"]
        if infilter:
            cmd.append(f"--infilter={infilter}")
        cmd += ["--convert-to", target, "--outdir", str(outdir), str(src)]
        run(cmd)
        produced = outdir / (src.stem + dst.suffix)
        if not produced.exists():
            raise ConversionError("LibreOffice produced no output")
        shutil.move(str(produced), str(dst))
    finally:
        shutil.rmtree(profile, ignore_errors=True)
        shutil.rmtree(outdir, ignore_errors=True)
```

`backend/app/converters/data.py`:
```python
import csv
import json
from pathlib import Path
from xml.parsers.expat import ExpatError

import openpyxl
import xmltodict

from app.errors import ConversionError
from app.registry import route
from app.tools import soffice_convert


@route("csv", "json")
def csv_to_json(src: Path, dst: Path, options: dict) -> list[str]:
    with src.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    dst.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return []


@route("json", "csv")
def json_to_csv(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        data = json.loads(src.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ConversionError(f"Invalid JSON: {exc}") from exc
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise ConversionError("JSON must be an object or a list of objects to become a table.")
    fields: list[str] = []
    for row in data:
        for key in row:
            if key not in fields:
                fields.append(key)
    nested = False
    with dst.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in data:
            clean = {}
            for k, v in row.items():
                if isinstance(v, (dict, list)):
                    nested = True
                    v = json.dumps(v, ensure_ascii=False)
                clean[k] = v
            writer.writerow(clean)
    return ["Nested values were stored as JSON text inside their cells."] if nested else []


@route("csv", "xlsx")
def csv_to_xlsx(src: Path, dst: Path, options: dict) -> list[str]:
    wb = openpyxl.Workbook()
    ws = wb.active
    with src.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            ws.append(row)  # kept as text so values like 007 are not changed
    wb.save(dst)
    return []


@route("xlsx", "csv")
def xlsx_to_csv(src: Path, dst: Path, options: dict) -> list[str]:
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        with dst.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            for row in ws.iter_rows(values_only=True):
                writer.writerow(["" if v is None else v for v in row])
        count = len(wb.worksheets)
        return [f"The workbook has {count} sheets; only '{ws.title}' was exported."] if count > 1 else []
    finally:
        wb.close()


@route("xlsx", "ods")
def xlsx_to_ods(src: Path, dst: Path, options: dict) -> list[str]:
    soffice_convert(src, dst)
    return []


@route("ods", "xlsx")
def ods_to_xlsx(src: Path, dst: Path, options: dict) -> list[str]:
    soffice_convert(src, dst)
    return []


@route("xml", "json")
def xml_to_json(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        data = xmltodict.parse(src.read_bytes())
    except ExpatError as exc:
        raise ConversionError(f"Invalid XML: {exc}") from exc
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return []


@route("json", "xml")
def json_to_xml(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        data = json.loads(src.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ConversionError(f"Invalid JSON: {exc}") from exc
    warnings: list[str] = []
    if not (isinstance(data, dict) and len(data) == 1 and not isinstance(next(iter(data.values())), list)):
        data = {"root": {"item": data}} if isinstance(data, list) else {"root": data}
        warnings.append("XML needs a single top element, so the data was wrapped in <root>.")
    try:
        dst.write_text(xmltodict.unparse(data, pretty=True), encoding="utf-8")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ConversionError(f"This JSON can't be written as XML: {exc}") from exc
    return warnings
```

`backend/app/converters/__init__.py`:
```python
# Each converter module registers its routes on import.
from app.converters import data  # noqa: F401
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_tools.py tests/test_data.py -v`
Expected: all passed (the LibreOffice test is skipped locally)

- [ ] **Step 5: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat: tool runner and data converters"
```

---

### Task 5: Document converters

**Files:**
- Create: `backend/app/converters/documents.py`
- Modify: `backend/app/converters/__init__.py`
- Test: `backend/tests/test_documents.py`

**Interfaces:**
- Consumes: `app.registry.route`, `app.registry` (`route(...)(fn)` is called directly in loops), `app.tools.run`, `app.tools.soffice_convert`.
- Produces routes: LibreOffice: docx↔odt, docx→pdf, odt→pdf, txt→docx, txt→odt, txt→pdf, pdf→docx. Pandoc: every pair from {md, html, docx, odt, epub} to {md, html, docx, odt, epub, txt} not covered by LibreOffice (and not identical). poppler: pdf→txt.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_documents.py`:
```python
import re
import zipfile

import app.converters  # noqa: F401
from app import pipeline, registry
from tests.helpers import needs


def run(tmp_path, name, text, src_fmt, dst_fmt):
    src = tmp_path / name
    src.write_text(text, encoding="utf-8")
    return pipeline.convert_file(src, src_fmt, dst_fmt, tmp_path / f"out_{dst_fmt}")


def test_expected_routes_are_registered():
    for pair in [("md", "html"), ("docx", "md"), ("html", "epub"), ("docx", "odt"), ("txt", "pdf"),
                 ("pdf", "txt"), ("pdf", "docx"), ("epub", "txt")]:
        assert registry.direct(*pair) is not None, pair
    assert registry.direct("txt", "md") is None  # reached by chaining, not directly
    assert registry.find_path("md", "pdf") == ["md", "docx", "pdf"]


@needs("pandoc")
def test_md_to_html(tmp_path):
    r = run(tmp_path, "in.md", "# Hello\n\nworld *there*\n", "md", "html")
    html = r.path.read_text(encoding="utf-8")
    assert "<h1" in html and "<em>there</em>" in html


@needs("pandoc")
def test_md_docx_md_roundtrip_keeps_heading_and_list(tmp_path):
    r = run(tmp_path, "in.md", "# Title\n\n- one\n- two\n", "md", "docx")
    back = pipeline.convert_file(r.path, "docx", "md", tmp_path / "back")
    text = back.path.read_text(encoding="utf-8")
    assert "Title" in text and "one" in text and "two" in text


@needs("soffice")
def test_txt_to_docx_and_odt_via_libreoffice(tmp_path):
    for fmt in ("docx", "odt"):
        r = run(tmp_path, "in.txt", "Hello *literal* stars\n", "txt", fmt)
        assert zipfile.is_zipfile(r.path)


@needs("soffice")
@needs("pdftotext")
def test_txt_to_pdf_and_back_to_text(tmp_path):
    pdf = run(tmp_path, "in.txt", "Hello PDF world\n", "txt", "pdf")
    assert pdf.path.read_bytes().startswith(b"%PDF")
    back = pipeline.convert_file(pdf.path, "pdf", "txt", tmp_path / "back")
    assert "Hello PDF world" in back.path.read_text(encoding="utf-8")


@needs("soffice")
def test_pdf_to_docx_keeps_text(tmp_path):
    pdf = run(tmp_path, "in.txt", "Hello editable world\n", "txt", "pdf")
    docx = pipeline.convert_file(pdf.path, "pdf", "docx", tmp_path / "docx")
    xml = zipfile.ZipFile(docx.path).read("word/document.xml").decode("utf-8")
    assert "Hello" in re.sub(r"<[^>]+>", "", xml)
    assert any("approximate" in w for w in docx.warnings)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_documents.py -v`
Expected: FAIL (`test_expected_routes_are_registered` fails because no document routes exist)

- [ ] **Step 3: Write the implementation**

`backend/app/converters/documents.py`:
```python
from pathlib import Path

from app.registry import ConvertFn, route
from app.tools import run, soffice_convert

_PANDOC_NAMES = {"md": "markdown", "html": "html", "docx": "docx", "odt": "odt", "epub": "epub", "txt": "plain"}
_PANDOC_SOURCES = ["md", "html", "docx", "odt", "epub"]
_PANDOC_TARGETS = ["md", "html", "docx", "odt", "epub", "txt"]

# Pairs LibreOffice handles better than Pandoc.
_LIBREOFFICE_PAIRS = [
    ("docx", "odt"),
    ("odt", "docx"),
    ("docx", "pdf"),
    ("odt", "pdf"),
    ("txt", "docx"),
    ("txt", "odt"),
    ("txt", "pdf"),
]


def _libreoffice(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        soffice_convert(src, dst)
        return []

    return convert


def _pandoc(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        cmd = ["pandoc", "-f", _PANDOC_NAMES[src_fmt], "-t", _PANDOC_NAMES[dst_fmt], "-o", str(dst), str(src)]
        if dst_fmt == "html":
            cmd.insert(1, "--standalone")
        run(cmd)
        return []

    return convert


for _s, _d in _LIBREOFFICE_PAIRS:
    route(_s, _d)(_libreoffice(_s, _d))

for _s in _PANDOC_SOURCES:
    for _d in _PANDOC_TARGETS:
        if _s != _d and (_s, _d) not in _LIBREOFFICE_PAIRS:
            route(_s, _d)(_pandoc(_s, _d))


@route("pdf", "docx")
def pdf_to_docx(src: Path, dst: Path, options: dict) -> list[str]:
    soffice_convert(src, dst, infilter="writer_pdf_import", filter_name="MS Word 2007 XML")
    return []


@route("pdf", "txt")
def pdf_to_txt(src: Path, dst: Path, options: dict) -> list[str]:
    run(["pdftotext", "-layout", "-enc", "UTF-8", str(src), str(dst)])
    return []
```

`backend/app/converters/__init__.py`:
```python
# Each converter module registers its routes on import.
from app.converters import data, documents  # noqa: F401
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_documents.py -v`
Expected: `test_expected_routes_are_registered` passes; tool-dependent tests are skipped locally.

- [ ] **Step 5: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat: document converters (pandoc, libreoffice, poppler)"
```

---

### Task 6: Image converters

**Files:**
- Create: `backend/app/converters/images.py`
- Modify: `backend/app/converters/__init__.py`
- Test: `backend/tests/test_images.py`

**Interfaces:**
- Consumes: `app.registry.route`, `app.tools.run`, `app.formats.FORMATS`.
- Produces routes:
  - Raster ↔ raster for every ordered pair in {png, jpg, webp, tiff, gif, heic} (Pillow). Options: `quality` (jpg default 95, webp/heic lossy only), `lossless` (webp and heic, default `true`).
  - svg→png (`scale` option, default 2), svg→pdf (vector kept) via `rsvg-convert`.
  - png/jpg/webp/gif → svg (picture embedded).
  - png/jpg/webp/tiff/gif/heic → pdf (img2pdf, JPEG passed through untouched).
  - pdf→png (`page` default 1, `dpi` default 200, capped at 600) via poppler.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_images.py`:
```python
import zipfile  # noqa: F401

import pytest
from PIL import Image

import app.converters  # noqa: F401
from app import pipeline, registry
from tests.helpers import make_image, needs


def convert(src, src_fmt, dst_fmt, tmp_path, options=None):
    return pipeline.convert_file(src, src_fmt, dst_fmt, tmp_path / f"out_{dst_fmt}", options)


def pixels(path):
    with Image.open(path) as im:
        return list(im.convert("RGB").getdata())


def test_all_raster_pairs_registered():
    raster = ["png", "jpg", "webp", "tiff", "gif", "heic"]
    for s in raster:
        for d in raster:
            if s != d:
                assert registry.direct(s, d) is not None, (s, d)


def test_png_to_jpg_flattens_transparency_onto_white(tmp_path):
    src = tmp_path / "in.png"
    Image.new("RGBA", (4, 4), (255, 0, 0, 0)).save(src)  # fully transparent
    r = convert(src, "png", "jpg", tmp_path)
    with Image.open(r.path) as im:
        assert im.mode == "RGB"
        assert all(c >= 250 for c in im.getpixel((1, 1)))
    assert any("transparent" in w for w in r.warnings)


@pytest.mark.parametrize("fmt", ["tiff", "webp"])
def test_lossless_roundtrip_is_pixel_identical(tmp_path, fmt):
    src = make_image(tmp_path / "in.png")
    mid = convert(src, "png", fmt, tmp_path)
    back = pipeline.convert_file(mid.path, fmt, "png", tmp_path / "back")
    assert pixels(back.path) == pixels(src)


def test_exif_survives_jpg_to_png(tmp_path):
    exif = Image.Exif()
    exif[315] = "Tester"  # Artist
    src = tmp_path / "in.jpg"
    Image.new("RGB", (8, 8), (10, 20, 30)).save(src, exif=exif)
    r = convert(src, "jpg", "png", tmp_path)
    with Image.open(r.path) as im:
        assert im.getexif().get(315) == "Tester"


def test_animated_gif_warns_about_first_frame(tmp_path):
    src = tmp_path / "in.gif"
    frames = [Image.new("RGB", (8, 8), c) for c in [(255, 0, 0), (0, 255, 0)]]
    frames[0].save(src, save_all=True, append_images=frames[1:])
    r = convert(src, "gif", "png", tmp_path)
    assert any("first of 2 frames" in w for w in r.warnings)


def test_heic_roundtrip_is_visually_identical(tmp_path):
    pytest.importorskip("pillow_heif")
    src = make_image(tmp_path / "in.png")
    mid = convert(src, "png", "heic", tmp_path)
    back = pipeline.convert_file(mid.path, "heic", "png", tmp_path / "back")
    a, b = pixels(src), pixels(back.path)
    assert len(a) == len(b)
    diff = sum(abs(x - y) for p, q in zip(a, b) for x, y in zip(p, q)) / (len(a) * 3)
    assert diff < 3


def test_png_to_svg_embeds_picture(tmp_path):
    src = make_image(tmp_path / "in.png")
    r = convert(src, "png", "svg", tmp_path)
    text = r.path.read_text(encoding="utf-8")
    assert text.startswith("<svg") and "data:image/png;base64," in text and 'width="32"' in text
    assert any("embedded" in w for w in r.warnings)


def test_png_to_pdf_makes_a_pdf_and_flattens_alpha(tmp_path):
    src = make_image(tmp_path / "in.png", mode="RGBA")
    r = convert(src, "png", "pdf", tmp_path)
    assert r.path.read_bytes().startswith(b"%PDF")
    assert any("white" in w for w in r.warnings)


def test_jpg_to_pdf_does_not_reencode(tmp_path):
    src = tmp_path / "in.jpg"
    Image.new("RGB", (16, 16), (200, 50, 50)).save(src, quality=90)
    r = convert(src, "jpg", "pdf", tmp_path)
    assert src.read_bytes() in r.path.read_bytes()  # original JPEG stream embedded as-is


@needs("pdftoppm")
@needs("pdfinfo")
def test_pdf_to_png_page_option_and_bounds(tmp_path):
    src = make_image(tmp_path / "in.png")
    pdf = convert(src, "png", "pdf", tmp_path)
    r = pipeline.convert_file(pdf.path, "pdf", "png", tmp_path / "pg", {"dpi": 96})
    with Image.open(r.path) as im:
        assert abs(im.width - 32) <= 2 and abs(im.height - 24) <= 2
    with pytest.raises(Exception, match="does not exist"):
        pipeline.convert_file(pdf.path, "pdf", "png", tmp_path / "pg2", {"page": 5})


@needs("rsvg-convert")
def test_svg_to_png_and_pdf(tmp_path):
    src = tmp_path / "in.svg"
    src.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="10">'
        '<rect width="20" height="10" fill="red"/></svg>'
    )
    png = convert(src, "svg", "png", tmp_path, {"scale": 2})
    with Image.open(png.path) as im:
        assert im.size == (40, 20)
    pdf = convert(src, "svg", "pdf", tmp_path)
    assert pdf.path.read_bytes().startswith(b"%PDF")


@needs("rsvg-convert")
def test_svg_cannot_read_other_local_files(tmp_path):
    secret = tmp_path / "secret.png"
    make_image(secret)
    src = tmp_path / "evil.svg"
    src.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="32" height="24"><image width="32" height="24" xlink:href="file:///{secret.as_posix().lstrip("/")}"/></svg>'
    )
    (tmp_path / "isolated").mkdir()
    isolated = tmp_path / "isolated" / "evil.svg"
    isolated.write_bytes(src.read_bytes())
    r = pipeline.convert_file(isolated, "svg", "png", tmp_path / "o")
    # librsvg refuses files outside the SVG's own directory: the picture must stay blank.
    with Image.open(r.path) as im:
        assert im.convert("RGBA").getextrema()[3] == (0, 0)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_images.py -v`
Expected: FAIL (`test_all_raster_pairs_registered` fails: routes do not exist)

- [ ] **Step 3: Write the implementation**

`backend/app/converters/images.py`:
```python
import base64
import re
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from app.errors import ConversionError
from app.formats import FORMATS
from app.registry import ConvertFn, route
from app.tools import run

pillow_heif.register_heif_opener()

_RASTER = ["png", "jpg", "webp", "tiff", "gif", "heic"]
_PIL_FORMAT = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP", "tiff": "TIFF", "gif": "GIF", "heic": "HEIF"}


def _has_alpha(im: Image.Image) -> bool:
    return im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)


def _flatten(im: Image.Image) -> Image.Image:
    """Return an RGB (or L) image with transparency filled with white."""
    if _has_alpha(im):
        rgba = im.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return im if im.mode in ("RGB", "L") else im.convert("RGB")


def _raster(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        warnings: list[str] = []
        with Image.open(src) as opened:
            icc = opened.info.get("icc_profile")
            frames = getattr(opened, "n_frames", 1)
            im = ImageOps.exif_transpose(opened)
            im.load()
            exif = im.getexif()

            kwargs: dict = {}
            if dst_fmt == "jpg":
                im = _flatten(im)
                kwargs.update(quality=int(options.get("quality", 95)), subsampling=0, optimize=True)
            elif im.mode not in ("RGB", "RGBA", "L", "LA", "P", "1") and dst_fmt != "tiff":
                im = im.convert("RGBA" if "A" in im.mode else "RGB")
            if dst_fmt == "webp":
                lossless = bool(options.get("lossless", True))
                kwargs.update(lossless=lossless, quality=int(options.get("quality", 100 if lossless else 90)))
            elif dst_fmt == "heic":
                lossless = bool(options.get("lossless", True))
                kwargs.update(quality=-1 if lossless else int(options.get("quality", 90)))
            elif dst_fmt == "tiff":
                kwargs.update(compression="tiff_lzw")
            if len(exif) and dst_fmt in ("jpg", "png", "webp", "heic"):
                kwargs["exif"] = exif.tobytes()
            if icc and dst_fmt in ("jpg", "png", "webp", "tiff", "heic"):
                kwargs["icc_profile"] = icc

            if frames > 1:
                warnings.append(f"Only the first of {frames} frames was converted.")
            im.save(dst, format=_PIL_FORMAT[dst_fmt], **kwargs)
        return warnings

    return convert


for _s in _RASTER:
    for _d in _RASTER:
        if _s != _d:
            route(_s, _d)(_raster(_s, _d))


def _embed_in_svg(src_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        with Image.open(src) as im:
            width, height = im.size
        data = base64.b64encode(src.read_bytes()).decode("ascii")
        mime = FORMATS[src_fmt].mime
        dst.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
            f'<image width="{width}" height="{height}" xlink:href="data:{mime};base64,{data}"/></svg>',
            encoding="utf-8",
        )
        return []

    return convert


for _s in ("png", "jpg", "webp", "gif"):
    route(_s, "svg")(_embed_in_svg(_s))


def _to_pdf(src_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        import img2pdf

        warnings: list[str] = []
        source = src
        if src_fmt != "jpg":
            # Normalise to a plain PNG (lossless) so img2pdf never re-compresses the pixels.
            with Image.open(src) as opened:
                im = ImageOps.exif_transpose(opened)
                if _has_alpha(im):
                    warnings.append("Transparent areas were filled with white.")
                source = dst.with_name(dst.stem + "_norm.png")
                _flatten(im).save(source, format="PNG")
        try:
            dst.write_bytes(img2pdf.convert(str(source)))
        except Exception as exc:  # img2pdf raises plain Exception subclasses
            raise ConversionError(f"Could not build a PDF from this image: {exc}") from exc
        finally:
            if source != src:
                source.unlink(missing_ok=True)
        return warnings

    return convert


for _s in _RASTER:
    route(_s, "pdf")(_to_pdf(_s))


@route("svg", "png")
def svg_to_png(src: Path, dst: Path, options: dict) -> list[str]:
    scale = float(options.get("scale", 2))
    if not 0 < scale <= 8:
        raise ConversionError("scale must be between 0 and 8")
    run(["rsvg-convert", "-f", "png", "-z", str(scale), "-o", str(dst), str(src)])
    return []


@route("svg", "pdf")
def svg_to_pdf(src: Path, dst: Path, options: dict) -> list[str]:
    run(["rsvg-convert", "-f", "pdf", "-o", str(dst), str(src)])
    return []


@route("pdf", "png")
def pdf_to_png(src: Path, dst: Path, options: dict) -> list[str]:
    page = int(options.get("page", 1))
    dpi = min(int(options.get("dpi", 200)), 600)
    info = run(["pdfinfo", str(src)]).stdout
    match = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
    pages = int(match.group(1)) if match else 1
    if not 1 <= page <= pages:
        raise ConversionError(f"Page {page} does not exist (the document has {pages} pages).")
    run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page), "-singlefile",
         str(src), str(dst.with_suffix(""))])
    if pages > 1:
        return [f"Only page {page} of {pages} was converted. Choose another with the 'page' option."]
    return []
```

`backend/app/converters/__init__.py`:
```python
# Each converter module registers its routes on import.
from app.converters import data, documents, images  # noqa: F401
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_images.py -v`
Expected: pure-Python tests pass; poppler/librsvg tests skip locally. If `test_heic_roundtrip_is_visually_identical` fails on the tolerance, print the measured `diff` and report it. Do not weaken the assertion without telling the user, because "lossless" HEIC is a promise made in the spec.

- [ ] **Step 5: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat: image converters (raster, svg, pdf)"
```

---

### Task 7: Audio and video converters

**Files:**
- Create: `backend/app/converters/media.py`
- Modify: `backend/app/converters/__init__.py`
- Test: `backend/tests/test_media.py`

**Interfaces:**
- Consumes: `app.registry.route`, `app.tools.run`, `app.errors.ConversionError`.
- Produces routes: every pair in {mp3, wav, flac}; video {mp4, mkv, mov} → audio {mp3, wav, flac}; every pair in {mp4, mkv, mov} (stream-copy first, falls back to high-quality re-encode); video → gif; gif → mp4. Options: `bitrate` (mp3, e.g. `"320k"`), `fps` and `width` (gif).

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_media.py`:
```python
import subprocess

import pytest

import app.converters  # noqa: F401
from app import pipeline, registry
from app.errors import ConversionError
from tests.helpers import needs, probe


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def test_media_routes_registered():
    for pair in [("mp3", "flac"), ("wav", "mp3"), ("mp4", "mkv"), ("mov", "mp3"), ("mp4", "gif"), ("gif", "mp4")]:
        assert registry.direct(*pair) is not None, pair


@needs("ffmpeg")
@needs("ffprobe")
def test_wav_flac_wav_roundtrip(tmp_path):
    wav = tmp_path / "in.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-ar", "44100", str(wav))
    flac = pipeline.convert_file(wav, "wav", "flac", tmp_path / "flac")
    assert probe(flac.path)["streams"][0]["codec_name"] == "flac"
    back = pipeline.convert_file(flac.path, "flac", "wav", tmp_path / "back")
    assert abs(float(probe(back.path)["format"]["duration"]) - 1.0) < 0.05
    assert flac.warnings == [] and back.warnings == []


@needs("ffmpeg")
@needs("ffprobe")
def test_wav_to_mp3_keeps_metadata_and_warns_lossy(tmp_path):
    wav = tmp_path / "in.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-metadata", "title=My Song", str(wav))
    r = pipeline.convert_file(wav, "wav", "mp3", tmp_path / "mp3", {"bitrate": "192k"})
    assert probe(r.path)["format"]["tags"].get("title") == "My Song"
    assert any("lossy" in w for w in r.warnings)


@needs("ffmpeg")
def test_bad_bitrate_is_rejected(tmp_path):
    wav = tmp_path / "in.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(wav))
    with pytest.raises(ConversionError, match="bitrate"):
        pipeline.convert_file(wav, "wav", "mp3", tmp_path / "o", {"bitrate": "-f"})


@needs("ffmpeg")
@needs("ffprobe")
def test_mp4_to_mkv_remuxes_without_reencoding(tmp_path):
    mp4 = tmp_path / "in.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10", "-c:v", "libx264",
           "-pix_fmt", "yuv420p", str(mp4))
    r = pipeline.convert_file(mp4, "mp4", "mkv", tmp_path / "mkv")
    assert probe(r.path)["streams"][0]["codec_name"] == "h264"
    assert not any("re-encoded" in w for w in r.warnings)


@needs("ffmpeg")
@needs("ffprobe")
def test_video_to_audio_and_gif_and_back(tmp_path):
    mp4 = tmp_path / "in.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(mp4))
    audio = pipeline.convert_file(mp4, "mp4", "flac", tmp_path / "a")
    assert probe(audio.path)["streams"][0]["codec_name"] == "flac"
    gif = pipeline.convert_file(mp4, "mp4", "gif", tmp_path / "g", {"fps": 5, "width": 32})
    assert gif.path.read_bytes()[:3] == b"GIF"
    mp4_again = pipeline.convert_file(gif.path, "gif", "mp4", tmp_path / "m")
    assert probe(mp4_again.path)["streams"][0]["codec_name"] == "h264"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_media.py -v`
Expected: FAIL (`test_media_routes_registered`)

- [ ] **Step 3: Write the implementation**

`backend/app/converters/media.py`:
```python
import re
from pathlib import Path

from app.errors import ConversionError
from app.registry import ConvertFn, route
from app.tools import run

_AUDIO = ["mp3", "wav", "flac"]
_VIDEO = ["mp4", "mkv", "mov"]
_BITRATE = re.compile(r"^\d{2,3}k$")


def _ffmpeg(*args: str) -> None:
    run(["ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error", *args])


def _audio_codec_args(dst_fmt: str, options: dict) -> list[str]:
    if dst_fmt == "mp3":
        bitrate = str(options.get("bitrate", "320k"))
        if not _BITRATE.match(bitrate):
            raise ConversionError("bitrate must look like 192k or 320k")
        return ["-c:a", "libmp3lame", "-b:a", bitrate, "-id3v2_version", "3"]
    if dst_fmt == "wav":
        return ["-c:a", "pcm_s24le"]
    return ["-c:a", "flac"]


def _to_audio(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        _ffmpeg("-i", str(src), "-vn", "-map", "0:a:0", "-map_metadata", "0",
                *_audio_codec_args(dst_fmt, options), str(dst))
        return []

    return convert


for _s in _AUDIO + _VIDEO:
    for _d in _AUDIO:
        if _s != _d:
            route(_s, _d)(_to_audio(_s, _d))


def _video_to_video(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        base = ["-i", str(src), "-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0"]
        try:
            _ffmpeg(*base, "-c", "copy", str(dst))  # no quality loss when the streams fit the container
            return []
        except ConversionError:
            dst.unlink(missing_ok=True)
        _ffmpeg(*base, "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "256k", str(dst))
        return ["The streams could not be copied as they are, so the video was re-encoded at very high quality (CRF 18)."]

    return convert


for _s in _VIDEO:
    for _d in _VIDEO:
        if _s != _d:
            route(_s, _d)(_video_to_video(_s, _d))


def _video_to_gif(src_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        fps = int(options.get("fps", 12))
        width = int(options.get("width", 480))
        if not (1 <= fps <= 30 and 16 <= width <= 1920):
            raise ConversionError("fps must be 1-30 and width 16-1920")
        graph = (
            f"fps={fps},scale={width}:-1:flags=lanczos,split[s0][s1];"
            "[s0]palettegen[p];[s1][p]paletteuse"
        )
        _ffmpeg("-i", str(src), "-vf", graph, "-an", "-loop", "0", str(dst))
        return []

    return convert


for _s in _VIDEO:
    route(_s, "gif")(_video_to_gif(_s))


@route("gif", "mp4")
def gif_to_mp4(src: Path, dst: Path, options: dict) -> list[str]:
    _ffmpeg("-i", str(src), "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264",
            "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dst))
    return []
```

`backend/app/converters/__init__.py`:
```python
# Each converter module registers its routes on import.
from app.converters import data, documents, images, media  # noqa: F401
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_media.py -v`
Expected: routes test passes; FFmpeg tests skip locally.

- [ ] **Step 5: Run the whole suite**

Run: `python -m pytest -v`
Expected: no failures (tool-dependent tests skipped).

- [ ] **Step 6: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat: audio and video converters (ffmpeg)"
```

---

### Task 8: Job store

**Files:**
- Create: `backend/app/jobs.py`, `backend/tests/conftest.py`
- Test: `backend/tests/test_jobs.py`

**Interfaces:**
- Consumes: `app.config.Settings`.
- Produces:
  - `app.jobs.JOB_ID_PATTERN: str` (`^[0-9a-f]{32}$`) and `JOB_ID_RE` (compiled).
  - `app.jobs.allocate(settings) -> tuple[str, Path]`: new job id and its created directory (contains an empty `.created` marker file).
  - `app.jobs.job_dir(settings, job_id) -> Path`.
  - `app.jobs.create_job(r, settings, job_id, *, filename: str, src_fmt: str, dst_fmt: str, options: dict, warnings: list[str]) -> None`.
  - `app.jobs.get_job(r, job_id) -> dict | None` with keys `status` (`queued|processing|done|failed`), `progress: int`, `src_fmt`, `dst_fmt`, `stem`, `options: dict`, `warnings: list[str]`, `error: str`, `output: str`.
  - `app.jobs.update_job(r, job_id, **fields) -> None` (no-op if the job expired; `warnings`/`options` accept lists/dicts).
  - `app.jobs.safe_stem(filename: str) -> str`.
  - Fixtures in `tests/conftest.py`: `settings` (tmp data dir), `redis_client` (fakeredis, `decode_responses=True`).

- [ ] **Step 1: Write the conftest and failing tests**

`backend/tests/conftest.py`:
```python
import fakeredis
import pytest

import app.converters  # noqa: F401  (registers routes for every test)
from app.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path / "data",
        redis_url="redis://unused:6379/0",
        max_upload_mb=1,
        rate_limit_per_minute=1000,
    )


@pytest.fixture
def redis_client():
    return fakeredis.FakeRedis(decode_responses=True)
```
(`data_dir` does not exist yet; `jobs.allocate` creates it with `parents=True`.)

`backend/tests/test_jobs.py`:
```python
from app import jobs


def test_allocate_creates_dir_and_marker(settings):
    job_id, d = jobs.allocate(settings)
    assert jobs.JOB_ID_RE.match(job_id)
    assert d == jobs.job_dir(settings, job_id)
    assert (d / ".created").exists()


def test_create_then_get_job(settings, redis_client):
    job_id, _ = jobs.allocate(settings)
    jobs.create_job(redis_client, settings, job_id, filename="My Photo.PNG", src_fmt="png", dst_fmt="jpg",
                    options={"quality": 80}, warnings=["lossy"])
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "queued" and job["progress"] == 0
    assert job["src_fmt"] == "png" and job["dst_fmt"] == "jpg"
    assert job["stem"] == "My Photo"
    assert job["options"] == {"quality": 80} and job["warnings"] == ["lossy"]
    assert redis_client.ttl(f"job:{job_id}") <= settings.job_ttl_seconds


def test_update_job_changes_fields(settings, redis_client):
    job_id, _ = jobs.allocate(settings)
    jobs.create_job(redis_client, settings, job_id, filename="a.csv", src_fmt="csv", dst_fmt="json",
                    options={}, warnings=[])
    jobs.update_job(redis_client, job_id, status="done", progress=100, warnings=["w"], output="out.json")
    job = jobs.get_job(redis_client, job_id)
    assert (job["status"], job["progress"], job["warnings"], job["output"]) == ("done", 100, ["w"], "out.json")


def test_update_does_not_resurrect_expired_job(redis_client):
    jobs.update_job(redis_client, "a" * 32, status="done")
    assert jobs.get_job(redis_client, "a" * 32) is None


def test_safe_stem_strips_paths_and_odd_characters():
    assert jobs.safe_stem("../../etc/passwd.png") == "passwd"
    assert jobs.safe_stem("my report (final)!.docx") == "my report _final__"
    assert jobs.safe_stem("....") == "converted"
    assert len(jobs.safe_stem("x" * 500 + ".png")) == 100
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_jobs.py -v`
Expected: FAIL with `ImportError` for `app.jobs`

- [ ] **Step 3: Write the implementation**

`backend/app/jobs.py`:
```python
import json
import re
import uuid
from pathlib import Path

from redis import Redis

from app.config import Settings

JOB_ID_PATTERN = r"^[0-9a-f]{32}$"
JOB_ID_RE = re.compile(JOB_ID_PATTERN)

_JSON_FIELDS = {"options", "warnings"}


def _key(job_id: str) -> str:
    return f"job:{job_id}"


def job_dir(settings: Settings, job_id: str) -> Path:
    if not JOB_ID_RE.match(job_id):
        raise ValueError("invalid job id")
    return settings.data_dir / job_id


def allocate(settings: Settings) -> tuple[str, Path]:
    job_id = uuid.uuid4().hex
    directory = job_dir(settings, job_id)
    directory.mkdir(parents=True)
    (directory / ".created").touch()
    return job_id, directory


def safe_stem(filename: str) -> str:
    stem = re.sub(r"[^\w\-. ]", "_", Path(filename).stem).strip(" .")
    return stem[:100] or "converted"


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
    key = _key(job_id)
    r.hset(
        key,
        mapping={
            "status": "queued",
            "progress": 0,
            "src_fmt": src_fmt,
            "dst_fmt": dst_fmt,
            "stem": safe_stem(filename),
            "options": json.dumps(options),
            "warnings": json.dumps(warnings),
            "error": "",
            "output": "",
        },
    )
    r.expire(key, settings.job_ttl_seconds)


def get_job(r: Redis, job_id: str) -> dict | None:
    raw = r.hgetall(_key(job_id))
    if not raw:
        return None
    job = dict(raw)
    job["progress"] = int(job["progress"])
    for field in _JSON_FIELDS:
        job[field] = json.loads(job[field])
    return job


def update_job(r: Redis, job_id: str, **fields) -> None:
    key = _key(job_id)
    if not r.exists(key):
        return  # expired: writing would recreate it without a TTL
    mapping = {k: json.dumps(v) if k in _JSON_FIELDS else v for k, v in fields.items()}
    r.hset(key, mapping=mapping)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_jobs.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add backend/app/jobs.py backend/tests
git commit -m "feat: redis-backed job store"
```

---

### Task 9: Conversion task (worker entrypoint)

**Files:**
- Create: `backend/app/tasks.py`
- Test: `backend/tests/test_tasks.py`

**Interfaces:**
- Consumes: `app.jobs.get_job/update_job/job_dir`, `app.pipeline.convert_file`, `app.errors.ConversionError`, `app.config.get_settings`.
- Produces: `app.tasks.run_conversion(job_id: str, redis_client: Redis | None = None, settings: Settings | None = None) -> None`. RQ calls it with only `job_id`; tests pass the other two. It reads `d/in.<src_fmt>`, writes `d/out.<dst_fmt>`, sets job status `processing` then `done` (with `output`, `warnings`, `progress=100`) or `failed` (with a friendly `error`), and always deletes the input file.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_tasks.py`:
```python
from app import jobs, tasks


def make_job(settings, r, filename, src_fmt, dst_fmt, content, options=None):
    job_id, d = jobs.allocate(settings)
    (d / f"in.{src_fmt}").write_text(content, encoding="utf-8")
    jobs.create_job(r, settings, job_id, filename=filename, src_fmt=src_fmt, dst_fmt=dst_fmt,
                    options=options or {}, warnings=[])
    return job_id, d


def test_successful_job(settings, redis_client):
    job_id, d = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "done" and job["progress"] == 100 and job["output"] == "out.json"
    assert (d / "out.json").exists()
    assert not (d / "in.csv").exists()  # input removed as soon as the job finishes


def test_conversion_error_marks_job_failed_with_message(settings, redis_client):
    job_id, d = make_job(settings, redis_client, "t.json", "json", "csv", "{nope")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "failed" and "Invalid JSON" in job["error"]
    assert not (d / "in.json").exists()


def test_unexpected_error_hides_internals(settings, redis_client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret internal detail /srv/app/x.py")

    monkeypatch.setattr(tasks.pipeline, "convert_file", boom)
    job_id, _ = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "failed"
    assert "secret" not in job["error"] and "unexpectedly" in job["error"]


def test_missing_job_is_ignored(settings, redis_client):
    tasks.run_conversion("f" * 32, redis_client=redis_client, settings=settings)  # must not raise
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_tasks.py -v`
Expected: FAIL with `ImportError` for `app.tasks`

- [ ] **Step 3: Write the implementation**

`backend/app/tasks.py`:
```python
import logging

from redis import Redis

from app import jobs, pipeline
from app.config import Settings, get_settings
from app.errors import ConversionError

log = logging.getLogger(__name__)


def run_conversion(job_id: str, redis_client: Redis | None = None, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    r = redis_client or Redis.from_url(settings.redis_url, decode_responses=True)
    job = jobs.get_job(r, job_id)
    if job is None:
        return

    directory = jobs.job_dir(settings, job_id)
    src = directory / f"in.{job['src_fmt']}"
    jobs.update_job(r, job_id, status="processing", progress=5)
    try:
        result = pipeline.convert_file(
            src,
            job["src_fmt"],
            job["dst_fmt"],
            directory,
            job["options"],
            on_progress=lambda p: jobs.update_job(r, job_id, progress=max(5, min(p, 95))),
        )
        jobs.update_job(
            r, job_id, status="done", progress=100, output=result.path.name, warnings=result.warnings
        )
    except ConversionError as exc:
        jobs.update_job(r, job_id, status="failed", error=str(exc))
    except Exception:
        log.exception("conversion job %s crashed", job_id)
        jobs.update_job(r, job_id, status="failed", error="Conversion failed unexpectedly. Please try another file.")
    finally:
        src.unlink(missing_ok=True)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_tasks.py -v`
Expected: 4 passed

- [ ] **Step 5: Commit**

```bash
git add backend/app/tasks.py backend/tests/test_tasks.py
git commit -m "feat: conversion task with failure handling"
```

---

### Task 10: HTTP API

**Files:**
- Create: `backend/app/deps.py`, `backend/app/main.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `app.main.app` (FastAPI). Dependencies in `app.deps`: `get_redis() -> Redis` (decoded responses), `get_enqueue() -> Callable[[str], None]`, `rate_limit(request) -> None`. Endpoints:
  - `GET /api/health` → `{"status": "ok"}`
  - `GET /api/formats` → `{"formats": {id: {"category", "mime", "lossy"}}, "targets": {src: [dst, ...]}}`
  - `POST /api/jobs` (multipart: `file`, `target`, optional `options` JSON string) → `202 {"job_id", "source_format", "target_format", "warnings"}`; errors: 400 bad target/options/unsupported pair, 413 too large, 415 unrecognised file, 429 rate limit.
  - `GET /api/jobs/{id}` → `{"id", "status", "progress", "source_format", "target_format", "warnings", "error", "download_url"}` (`download_url` only when done); 404 unknown, 422 malformed id.
  - `GET /api/jobs/{id}/events` → `text/event-stream`, one `data: {...}` event per change until done/failed.
  - `GET /api/jobs/{id}/download` → file; 404 unknown, 409 not finished, 410 file gone.

- [ ] **Step 1: Write the failing tests**

Add this fixture block to the **end** of `backend/tests/conftest.py`:
```python
from fastapi.testclient import TestClient

from app import tasks
from app.config import get_settings
from app.deps import get_enqueue, get_redis
from app.main import app


@pytest.fixture
def make_client(settings, redis_client):
    def factory(run_inline: bool = True):
        def enqueue(job_id):
            if run_inline:
                tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)

        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_redis] = lambda: redis_client
        app.dependency_overrides[get_enqueue] = lambda: enqueue
        return TestClient(app)

    yield factory
    app.dependency_overrides.clear()
```

`backend/tests/test_api.py`:
```python
import json


def post(client, data=b"a,b\n1,2\n", name="t.csv", target="json", options=None):
    form = {"target": target}
    if options is not None:
        form["options"] = json.dumps(options)
    return client.post("/api/jobs", files={"file": (name, data)}, data=form)


def test_health(make_client):
    assert make_client().get("/api/health").json() == {"status": "ok"}


def test_formats_lists_targets(make_client):
    body = make_client().get("/api/formats").json()
    assert body["formats"]["png"] == {"category": "image", "mime": "image/png", "lossy": False}
    assert "json" in body["targets"]["csv"] and "pdf" in body["targets"]["docx"]
    assert "csv" not in body["targets"]["csv"]


def test_full_flow_csv_to_json(make_client):
    client = make_client()
    r = post(client)
    assert r.status_code == 202
    body = r.json()
    assert body["source_format"] == "csv" and body["target_format"] == "json"
    job = client.get(f"/api/jobs/{body['job_id']}").json()
    assert job["status"] == "done" and job["progress"] == 100
    assert job["download_url"] == f"/api/jobs/{body['job_id']}/download"
    dl = client.get(job["download_url"])
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("application/json")
    assert 'filename="t.json"' in dl.headers["content-disposition"]
    assert json.loads(dl.content) == [{"a": "1", "b": "2"}]


def test_warnings_returned_at_creation(make_client):
    # png -> jpg is lossy and flattens transparency
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (4, 4), (255, 0, 0, 0)).save(buf, format="PNG")
    r = post(make_client(), data=buf.getvalue(), name="a.png", target="jpg")
    assert r.status_code == 202
    assert any("lossy" in w for w in r.json()["warnings"])


def test_unrecognised_file_is_415(make_client):
    r = post(make_client(), data=b"\xff\xfe\x00garbage", name="x.csv")
    assert r.status_code == 415


def test_unknown_target_is_400(make_client):
    assert post(make_client(), target="exe").status_code == 400


def test_unsupported_pair_is_400(make_client):
    r = post(make_client(), target="mp4")
    assert r.status_code == 400 and "convert" in r.json()["detail"]


def test_same_format_is_400(make_client):
    assert post(make_client(), target="csv").status_code == 400


def test_bad_options_is_400(make_client):
    client = make_client()
    form = {"target": "json", "options": "[1]"}
    r = client.post("/api/jobs", files={"file": ("t.csv", b"a\n1\n")}, data=form)
    assert r.status_code == 400


def test_too_large_is_413_and_nothing_left_on_disk(make_client, settings):
    big = b"a,b\n" + b"1,2\n" * (600 * 1024)  # > 1 MB limit from the fixture
    r = post(make_client(), data=big)
    assert r.status_code == 413
    assert list(settings.data_dir.iterdir()) == []


def test_conversion_failure_is_reported(make_client):
    client = make_client()
    job_id = post(client, data=b"{nope", name="t.json", target="csv").json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "failed" and "Invalid JSON" in job["error"]
    assert "download_url" not in job


def test_download_before_done_is_409_and_unknown_is_404(make_client):
    client = make_client(run_inline=False)
    job_id = post(client).json()["job_id"]
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "queued"
    assert client.get(f"/api/jobs/{job_id}/download").status_code == 409
    assert client.get(f"/api/jobs/{'0' * 32}").status_code == 404
    assert client.get(f"/api/jobs/{'0' * 32}/download").status_code == 404


def test_malformed_job_id_is_422(make_client):
    assert make_client().get("/api/jobs/not-an-id").status_code == 422


def test_events_stream_ends_with_final_state(make_client):
    client = make_client()
    job_id = post(client).json()["job_id"]
    r = client.get(f"/api/jobs/{job_id}/events")
    assert r.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["status"] == "done"


def test_rate_limit(make_client, settings):
    settings.rate_limit_per_minute = 2
    client = make_client()
    assert post(client).status_code == 202
    assert post(client).status_code == 202
    assert post(client).status_code == 429
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_api.py -v`
Expected: FAIL (collection error: `ImportError: cannot import name 'get_enqueue' from 'app.deps'`)

- [ ] **Step 3: Write the implementation**

`backend/app/deps.py`:
```python
import time
from collections.abc import Callable
from functools import lru_cache

from fastapi import Depends, HTTPException, Request
from redis import Redis

from app.config import Settings, get_settings
from app.registry import MAX_HOPS


@lru_cache
def _redis(url: str) -> Redis:
    return Redis.from_url(url, decode_responses=True)


def get_redis(settings: Settings = Depends(get_settings)) -> Redis:
    return _redis(settings.redis_url)


def get_enqueue(settings: Settings = Depends(get_settings)) -> Callable[[str], None]:
    def enqueue(job_id: str) -> None:
        from rq import Queue  # imported lazily: rq does not import on Windows dev machines

        # RQ needs a connection that returns bytes, unlike our decoded one.
        queue = Queue("conversions", connection=Redis.from_url(settings.redis_url))
        queue.enqueue(
            "app.tasks.run_conversion",
            job_id,
            job_timeout=settings.tool_timeout_seconds * MAX_HOPS + 120,
            result_ttl=0,
            failure_ttl=settings.job_ttl_seconds,
        )

    return enqueue


def rate_limit(
    request: Request,
    r: Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> None:
    ip = request.client.host if request.client else "unknown"
    key = f"rate:{ip}:{int(time.time() // 60)}"
    count = r.incr(key)
    if count == 1:
        r.expire(key, 70)
    if count > settings.rate_limit_per_minute:
        raise HTTPException(status_code=429, detail="Too many conversions. Please wait a minute and try again.")
```

`backend/app/main.py`:
```python
import asyncio
import json
import shutil
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Form, HTTPException, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, StreamingResponse
from redis import Redis

from app import jobs, pipeline, registry
from app.config import Settings, get_settings
from app.deps import get_enqueue, get_redis, rate_limit
from app.formats import ALIASES, FORMATS, detect_format

JobId = Annotated[str, PathParam(pattern=jobs.JOB_ID_PATTERN)]

router = APIRouter(prefix="/api")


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
    job = jobs.get_job(r, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found or already expired.")
    return job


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
    file: UploadFile,
    target: Annotated[str, Form()],
    options: Annotated[str, Form()] = "{}",
    settings: Settings = Depends(get_settings),
    r: Redis = Depends(get_redis),
    enqueue=Depends(get_enqueue),
) -> dict:
    target = ALIASES.get(target.lower(), target.lower())
    if target not in FORMATS:
        raise HTTPException(status_code=400, detail=f"Unknown target format '{target}'.")
    try:
        opts = json.loads(options)
    except json.JSONDecodeError:
        opts = None
    if not isinstance(opts, dict):
        raise HTTPException(status_code=400, detail="options must be a JSON object.")

    job_id, directory = jobs.allocate(settings)
    staging = directory / "upload.tmp"
    try:
        size = 0
        with staging.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise HTTPException(
                        status_code=413, detail=f"File is larger than the {settings.max_upload_mb} MB limit."
                    )
                out.write(chunk)
        src_fmt = detect_format(staging, file.filename or "")
        if src_fmt is None:
            raise HTTPException(status_code=415, detail="We don't recognise this file type.")
        if target not in registry.targets_for(src_fmt):
            raise HTTPException(
                status_code=400, detail=f"We can't convert {src_fmt.upper()} to {target.upper()}."
            )
        staging.rename(directory / f"in.{src_fmt}")
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise

    warnings = pipeline.preview_warnings(src_fmt, target)
    jobs.create_job(
        r, settings, job_id, filename=file.filename or "", src_fmt=src_fmt, dst_fmt=target,
        options=opts, warnings=warnings,
    )
    enqueue(job_id)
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
    path = jobs.job_dir(settings, job_id) / job["output"]
    if not path.exists():
        raise HTTPException(status_code=410, detail="The converted file has already been deleted.")
    return FileResponse(
        path, media_type=FORMATS[job["dst_fmt"]].mime, filename=f"{job['stem']}.{job['dst_fmt']}"
    )


app = FastAPI(title="Universal Converter API")
app.include_router(router)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_api.py -v`
Expected: all passed

- [ ] **Step 5: Run the whole suite**

Run: `python -m pytest -v`
Expected: no failures

- [ ] **Step 6: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat: HTTP API with uploads, status, SSE and downloads"
```

---

### Task 11: Cleanup service

**Files:**
- Create: `backend/app/cleanup.py`
- Test: `backend/tests/test_cleanup.py`

**Interfaces:**
- Consumes: `app.jobs.JOB_ID_RE`, `app.config.get_settings`.
- Produces: `app.cleanup.purge_expired(data_dir: Path, ttl_seconds: int, now: float | None = None) -> int` (returns the number of job folders removed; age is measured from the `.created` marker); `app.cleanup.main() -> None` (loops every 300 s; run with `python -m app.cleanup`).

- [ ] **Step 1: Write the failing test**

`backend/tests/test_cleanup.py`:
```python
import os

from app import cleanup, jobs


def make(settings, age_seconds, now):
    job_id, d = jobs.allocate(settings)
    (d / "out.json").write_text("{}")
    stamp = now - age_seconds
    os.utime(d / ".created", (stamp, stamp))
    return d


def test_purges_only_expired_job_folders(settings):
    now = 1_000_000.0
    old = make(settings, 3601, now)
    fresh = make(settings, 60, now)
    stray = settings.data_dir / "not-a-job"
    stray.mkdir()
    removed = cleanup.purge_expired(settings.data_dir, 3600, now=now)
    assert removed == 1
    assert not old.exists() and fresh.exists() and stray.exists()


def test_missing_data_dir_is_fine(tmp_path):
    assert cleanup.purge_expired(tmp_path / "nope", 3600) == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_cleanup.py -v`
Expected: FAIL with `ImportError` for `app.cleanup`

- [ ] **Step 3: Write the implementation**

`backend/app/cleanup.py`:
```python
import logging
import shutil
import time
from pathlib import Path

from app.config import get_settings
from app.jobs import JOB_ID_RE

log = logging.getLogger(__name__)
INTERVAL_SECONDS = 300


def purge_expired(data_dir: Path, ttl_seconds: int, now: float | None = None) -> int:
    if not data_dir.is_dir():
        return 0
    now = time.time() if now is None else now
    removed = 0
    for entry in data_dir.iterdir():
        if not (entry.is_dir() and JOB_ID_RE.match(entry.name)):
            continue
        marker = entry / ".created"
        created = marker.stat().st_mtime if marker.exists() else entry.stat().st_mtime
        if now - created > ttl_seconds:
            shutil.rmtree(entry, ignore_errors=True)
            removed += 1
    return removed


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    while True:
        removed = purge_expired(settings.data_dir, settings.job_ttl_seconds)
        if removed:
            log.info("removed %d expired job folders", removed)
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_cleanup.py -v`
Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add backend/app/cleanup.py backend/tests/test_cleanup.py
git commit -m "feat: expired job cleanup service"
```

---

### Task 12: Docker image, Compose stack and README

**Files:**
- Create: `backend/Dockerfile`, `backend/.dockerignore`, `docker-compose.yml`, `README.md`

**Interfaces:**
- Consumes: the whole backend.
- Produces: a Docker image with stages `runtime` and `test`; Compose services `redis`, `api` (port 8000), `worker`, `cleanup`, and profile-gated `tests`. Network `backend` is `internal: true` (no outbound access); only `api` also joins the default network.

**Prerequisite:** Docker Desktop (or Docker Engine + Compose v2) installed and running.

- [ ] **Step 1: Write the Docker files**

`backend/.dockerignore`:
```
.venv
__pycache__
.pytest_cache
*.pyc
```

`backend/Dockerfile`:
```dockerfile
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv \
    CONVERTER_DATA_DIR=/data

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg pandoc poppler-utils librsvg2-bin \
        libreoffice-writer libreoffice-calc \
        fonts-dejavu fonts-liberation tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

RUN useradd --create-home --uid 10001 app && mkdir /data && chown app /data
USER app

ENTRYPOINT ["tini", "--"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]


FROM runtime AS test
USER root
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
USER app
CMD ["pytest", "-v", "-ra"]
```

`docker-compose.yml`:
```yaml
services:
  redis:
    image: redis:7-alpine
    command: ["redis-server", "--save", "", "--appendonly", "no"]
    networks: [backend]
    restart: unless-stopped

  api:
    build: { context: ./backend, target: runtime }
    environment:
      CONVERTER_REDIS_URL: redis://redis:6379/0
    volumes: [data:/data]
    ports: ["8000:8000"]
    depends_on: [redis]
    networks: [backend, default]
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"]
      interval: 15s
      timeout: 5s
      retries: 5
    security_opt: ["no-new-privileges:true"]
    cap_drop: [ALL]
    restart: unless-stopped

  worker:
    build: { context: ./backend, target: runtime }
    command: ["rq", "worker", "conversions", "--url", "redis://redis:6379/0"]
    environment:
      CONVERTER_REDIS_URL: redis://redis:6379/0
    volumes: [data:/data]
    depends_on: [redis]
    networks: [backend]   # internal network: no outbound internet
    mem_limit: 2g
    cpus: 2
    pids_limit: 512
    security_opt: ["no-new-privileges:true"]
    cap_drop: [ALL]
    restart: unless-stopped

  cleanup:
    build: { context: ./backend, target: runtime }
    command: ["python", "-m", "app.cleanup"]
    volumes: [data:/data]
    networks: [backend]
    mem_limit: 128m
    cap_drop: [ALL]
    restart: unless-stopped

  tests:
    profiles: [test]
    build: { context: ./backend, target: test }
    networks: [backend]

networks:
  backend:
    internal: true

volumes:
  data:
```

`README.md`:
```markdown
# Universal File Converter

Free converter for documents, images, audio/video and spreadsheets. Files are deleted automatically after 1 hour. No accounts.

## Run it

    docker compose up --build

The API is then at http://localhost:8000 (docs at http://localhost:8000/docs).

## Try it

    curl -F file=@notes.md -F target=docx http://localhost:8000/api/jobs
    curl http://localhost:8000/api/jobs/<job_id>
    curl -OJ http://localhost:8000/api/jobs/<job_id>/download

## Test it

    docker compose --profile test run --rm tests

Design: `docs/superpowers/specs/`. Plans: `docs/superpowers/plans/`.
```

- [ ] **Step 2: Run the full test suite inside Docker**

Run: `docker compose --profile test run --rm --build tests`
Expected: everything passes with **no skipped tests** (`-ra` prints skip reasons; there must be none). Any failure here is a real finding, such as a wrong flag for LibreOffice, Pandoc or FFmpeg. Fix the converter and re-run. Do not skip or loosen tests without telling the user.

- [ ] **Step 3: Start the stack and smoke-test it**

```bash
docker compose up -d --build
```
Wait until `docker compose ps` shows `api` as healthy, then:
```bash
printf 'name,age\nAda,36\n' > /tmp/smoke.csv
curl -s -F file=@/tmp/smoke.csv -F target=xlsx http://localhost:8000/api/jobs
```
Expected: `202` JSON containing `job_id`. Then:
```bash
curl -s http://localhost:8000/api/jobs/<job_id>
curl -s -o /tmp/smoke.xlsx -w "%{http_code}\n" http://localhost:8000/api/jobs/<job_id>/download
```
Expected: status `done`, then `200`. Windows PowerShell users can use `Invoke-RestMethod -Method Post -Form @{file=Get-Item smoke.csv; target="xlsx"} http://localhost:8000/api/jobs`.

- [ ] **Step 4: Verify the worker has no outbound network and runs as non-root**

```bash
docker compose exec worker python -c "import urllib.request; urllib.request.urlopen('https://example.com', timeout=5)"
docker compose exec worker id -u
```
Expected: the first command fails with a network error; the second prints `10001`.

- [ ] **Step 5: Verify cleanup removes expired jobs**

```bash
docker compose exec -e CONVERTER_JOB_TTL_SECONDS=1 cleanup python -c "import time; from app.cleanup import purge_expired; from pathlib import Path; time.sleep(2); print(purge_expired(Path('/data'), 1))"
```
Expected: prints the number of job folders removed (at least 1 if the smoke job exists).

- [ ] **Step 6: Shut down and commit**

```bash
docker compose down
git add backend/Dockerfile backend/.dockerignore docker-compose.yml README.md
git commit -m "feat: dockerise the engine with compose stack"
```

---

### Task 13: Continuous integration

**Files:**
- Create: `.github/workflows/ci.yml`

**Interfaces:**
- Consumes: `docker-compose.yml` (`tests` service).

- [ ] **Step 1: Write the workflow**

`.github/workflows/ci.yml`:
```yaml
name: CI
on:
  push:
    branches: [main]
  pull_request:

jobs:
  backend:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run the full test suite in Docker
        run: docker compose --profile test run --rm --build tests
      - name: Build the runtime images
        run: docker compose build api worker cleanup
```

- [ ] **Step 2: Validate the YAML locally**

Run: `python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml')); print('ok')"`
Expected: `ok` (install PyYAML with `python -m pip install pyyaml` if needed).

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/ci.yml
git commit -m "ci: run docker test suite and build images"
```

Pushing this file to GitHub needs credentials that are allowed to write workflow files. Ask the user before pushing anything.

---

## Self-review against the spec

| Spec requirement | Covered by |
|---|---|
| Docker Compose services api / worker / redis / cleanup | Task 12 |
| `web` service (nginx + PWA) | **Not in this plan**: belongs to the Web UI plan |
| Conversion routing with chaining, UI shows only existing conversions | Tasks 3, 10 (`/api/formats`) |
| All v1 format categories | Tasks 4-7 |
| Lossless default, quality options only for lossy targets | Tasks 6, 7 |
| Metadata preserved | Tasks 6 (EXIF/ICC), 7 (`-map_metadata`) |
| Warnings when information would be lost, shown before confirm | Task 3 (`fidelity`), Task 10 (`warnings` in `POST /api/jobs`, `GET /api/formats`) |
| Max upload, timeouts, env-configurable | Tasks 1, 4 (`tools.run`), 10 |
| Content-based type detection | Task 2 |
| Non-root workers, CPU/memory limits, no outbound network | Task 12 |
| Rate limiting per IP | Task 10 |
| Random ids, sanitised names | Tasks 8, 10 |
| Friendly errors, failed jobs cleaned up | Tasks 9, 10 |
| 1-hour deletion | Tasks 8 (Redis TTL), 9 (input removed), 11 |
| Golden/round-trip tests, API tests, CI builds Docker | Tasks 4-7, 10, 13 |
| Playwright UI smoke test | Web UI plan |

**Known follow-ups for the next plans:**
- The rate limit keys on the TCP peer address. Once nginx fronts the API, the `web` plan must pass `X-Forwarded-For` and `rate_limit` must read it from the trusted proxy only.
- `pdf → png` renders one page per job. A "all pages as ZIP" output is a possible later feature.
- Progress is per conversion step, not per percentage inside FFmpeg.
