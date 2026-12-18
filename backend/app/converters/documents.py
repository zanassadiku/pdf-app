import logging
from pathlib import Path

from app.errors import ConversionError
from app.registry import ConvertFn, route
from app.tools import run, soffice_convert

log = logging.getLogger(__name__)

MAX_DOC_BYTES = 100 * 1024 * 1024

_TOO_BIG = "This document is too large to convert."
_NO_OUTPUT = "The document could not be converted."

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


def _check_input(src: Path) -> None:
    try:
        size = src.stat().st_size
    except OSError as exc:
        log.warning("could not stat input: %s", exc)
        raise ConversionError(_NO_OUTPUT) from exc
    if size > MAX_DOC_BYTES:
        raise ConversionError(_TOO_BIG)


def _check_output(dst: Path) -> None:
    if not dst.exists():
        log.warning("converter produced no output file")
        raise ConversionError(_NO_OUTPUT)


_IMAGE_MARKERS = {"md": "![", "html": "<img"}


def _has_image_ref(src: Path, marker: str) -> bool:
    try:
        return marker in src.read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False


def _libreoffice(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        _check_input(src)
        soffice_convert(src, dst)
        return []

    return convert


def _pandoc(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        _check_input(src)
        # --sandbox: untrusted input must not make pandoc read local files or fetch URLs
        cmd = [
            "pandoc", "--sandbox", "-f", _PANDOC_NAMES[src_fmt], "-t", _PANDOC_NAMES[dst_fmt],
            "-o", str(dst), str(src),
        ]
        if dst_fmt == "html":
            cmd.insert(1, "--standalone")
        run(cmd)
        _check_output(dst)
        if dst_fmt in {"docx", "odt", "epub"} and src_fmt in _IMAGE_MARKERS and _has_image_ref(src, _IMAGE_MARKERS[src_fmt]):
            return ["Images linked from the file are not included."]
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
    _check_input(src)
    soffice_convert(src, dst, infilter="writer_pdf_import", filter_name="MS Word 2007 XML")
    return []


@route("pdf", "txt")
def pdf_to_txt(src: Path, dst: Path, options: dict) -> list[str]:
    _check_input(src)
    run(["pdftotext", "-layout", "-enc", "UTF-8", str(src), str(dst)])
    _check_output(dst)
    try:
        empty = not dst.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError as exc:
        log.warning("could not read pdftotext output: %s", exc)
        raise ConversionError(_NO_OUTPUT) from exc
    return ["No text found; the PDF may be scanned."] if empty else []
