import json
import logging
import re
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


def _libreoffice(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        _check_input(src)
        soffice_convert(src, dst)
        return []

    return convert


# Debian's pandoc loads its data files (reference.docx, epub.css, ...) at run time, which `--sandbox`
# forbids, so the docx/odt/epub *writers* cannot run sandboxed. For those targets the untrusted input is
# parsed in a sandboxed first stage into pandoc's JSON AST; the AST is then stripped of everything that
# can make the (unsandboxed) writer touch the filesystem or network - images (the writer would read the
# referenced path) and document metadata (cover-image, stylesheet, ... keys) - before the second stage.
_BINARY_TARGETS = {"docx", "odt", "epub"}
_KEEP_META = {"title", "author", "date", "lang"}


_RAW_TYPES = {"RawBlock", "RawInline"}


def _strip_ast(node):
    """Replace every Image with its alt text and drop every raw node, recursively.

    Raw nodes are dropped because the epub writer fetches/embeds files referenced from raw HTML
    (<img>, <video>, <audio> ...), verified against pandoc 2.17.
    """
    if isinstance(node, list):
        out = []
        for item in node:
            if isinstance(item, dict) and item.get("t") == "Image":
                out.extend(_strip_ast(item["c"][1]))
            elif isinstance(item, dict) and item.get("t") in _RAW_TYPES:
                continue
            else:
                out.append(_strip_ast(item))
        return out
    if isinstance(node, dict):
        return {k: _strip_ast(v) for k, v in node.items()}
    return node


def _sanitize_ast(ast_path: Path) -> bool:
    """Sanitise the AST in place (blocks and kept metadata); return True if any image was removed."""
    try:
        raw = ast_path.read_text(encoding="utf-8")
        had_images = re.search(r'"t"\s*:\s*"Image"', raw) is not None
        ast = json.loads(raw)
        ast["meta"] = {k: _strip_ast(v) for k, v in ast.get("meta", {}).items() if k in _KEEP_META}
        ast["blocks"] = _strip_ast(ast["blocks"])
        ast_path.write_text(json.dumps(ast), encoding="utf-8")
        return had_images
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("could not sanitise pandoc AST: %s", exc)
        raise ConversionError(_NO_OUTPUT) from exc


def _pandoc(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        _check_input(src)
        # --sandbox: untrusted input must not make pandoc read local files or fetch URLs
        dropped_images = False
        if dst_fmt in _BINARY_TARGETS:
            ast = dst.with_name(dst.name + ".ast.json")
            try:
                run(["pandoc", "--sandbox", "-f", _PANDOC_NAMES[src_fmt], "-t", "json", "-o", str(ast), str(src)])
                _check_output(ast)
                dropped_images = _sanitize_ast(ast)
                run(["pandoc", "-f", "json", "-t", _PANDOC_NAMES[dst_fmt], "-o", str(dst), str(ast)])
            finally:
                ast.unlink(missing_ok=True)
        else:
            cmd = [
                "pandoc", "--sandbox", "-f", _PANDOC_NAMES[src_fmt], "-t", _PANDOC_NAMES[dst_fmt],
                "-o", str(dst), str(src),
            ]
            if dst_fmt == "html":
                cmd.insert(1, "--standalone")
            run(cmd)
        _check_output(dst)
        if dropped_images:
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
