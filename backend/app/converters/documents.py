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
# Only these images survive: the pixels are inside the URL itself, so pandoc decodes them with no
# file or network access. Strictly validated here (no svg: pandoc would shell out to rsvg-convert).
_DATA_URI_RE = re.compile(r"data:image/(?:png|jpe?g|gif|webp);base64,[A-Za-z0-9+/]+={0,2}")
MAX_DATA_URI_CHARS = 20 * 1024 * 1024
_RTS = ["+RTS", "-M1024m", "-RTS"]  # cap pandoc's heap (checked to work with pandoc 2.17)

IMAGES_DROPPED = ("Pictures in the original file (embedded or linked) were left out of the result; "
                  "only pictures embedded as data: URLs are kept.")
RAW_DROPPED = "Raw HTML, LaTeX or other embedded markup in the original file was left out."


def _keep_image(item: dict) -> bool:
    try:
        url = item["c"][2][0]
    except (KeyError, IndexError, TypeError):
        return False
    return isinstance(url, str) and len(url) <= MAX_DATA_URI_CHARS and _DATA_URI_RE.fullmatch(url) is not None


def _strip_ast(node, stats: dict):
    """Drop unsafe images (keep data: URI ones; others become their alt text) and every raw node.

    Raw nodes are dropped because the epub writer fetches/embeds files referenced from raw HTML
    (<img>, <video>, <audio> ...), verified against pandoc 2.17.
    """
    if isinstance(node, list):
        out = []
        for item in node:
            if isinstance(item, dict) and item.get("t") == "Image":
                if _keep_image(item):
                    out.append({**item, "c": [item["c"][0], _strip_ast(item["c"][1], stats), item["c"][2]]})
                else:
                    stats["images"] = True
                    out.extend(_strip_ast(item["c"][1], stats))
            elif isinstance(item, dict) and item.get("t") in _RAW_TYPES:
                stats["raw"] = True
            else:
                out.append(_strip_ast(item, stats))
        return out
    if isinstance(node, dict):
        return {k: _strip_ast(v, stats) for k, v in node.items()}
    return node


def _sanitize_ast(ast_path: Path) -> dict:
    """Sanitise the AST in place (blocks and kept metadata).

    Returns {"images": bool, "raw": bool}: whether any image / raw node had to be removed.
    """
    stats = {"images": False, "raw": False}
    try:
        ast = json.loads(ast_path.read_text(encoding="utf-8"))
        ast["meta"] = {k: _strip_ast(v, stats) for k, v in ast.get("meta", {}).items() if k in _KEEP_META}
        ast["blocks"] = _strip_ast(ast["blocks"], stats)
        ast_path.write_text(json.dumps(ast), encoding="utf-8")
        return stats
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("could not sanitise pandoc AST: %s", exc)
        raise ConversionError(_NO_OUTPUT) from exc


def _pandoc(src_fmt: str, dst_fmt: str) -> ConvertFn:
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        _check_input(src)
        # --sandbox: untrusted input must not make pandoc read local files or fetch URLs
        stats = {"images": False, "raw": False}
        if dst_fmt in _BINARY_TARGETS:
            ast = dst.with_name(dst.name + ".ast.json")
            try:
                run(["pandoc", "--sandbox", *_RTS, "-f", _PANDOC_NAMES[src_fmt], "-t", "json", "-o", str(ast), str(src)])
                _check_output(ast)
                stats = _sanitize_ast(ast)
                run(["pandoc", *_RTS, "-f", "json", "-t", _PANDOC_NAMES[dst_fmt], "-o", str(dst), str(ast)])
            finally:
                ast.unlink(missing_ok=True)
        else:
            cmd = [
                "pandoc", "--sandbox", *_RTS, "-f", _PANDOC_NAMES[src_fmt], "-t", _PANDOC_NAMES[dst_fmt],
                "-o", str(dst), str(src),
            ]
            if dst_fmt == "html":
                cmd.insert(1, "--standalone")
            run(cmd)
        _check_output(dst)
        out = []
        if stats["images"]:
            out.append(IMAGES_DROPPED)
        if stats["raw"]:
            out.append(RAW_DROPPED)
        return out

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
