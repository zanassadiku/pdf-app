"""Edit & secure tools: page numbers, watermark, crop (pikepdf + reportlab overlays), protect, unlock."""
import contextlib
import io
from pathlib import Path

import pikepdf
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from app.errors import ConversionError
from app.pdftools import pages, pdfio
from app.pdftools.spec import Opt, ToolResult, ToolSpec, register

_DEJAVU = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
_COLORS = {"gray": (0.5, 0.5, 0.5), "rose": (0.85, 0.54, 0.6), "berry": (0.56, 0.18, 0.36), "black": (0, 0, 0)}
_font_name: str | None = None


def font() -> str:
    """DejaVu Sans (full Latin/Cyrillic/Greek coverage) when the image has it, else built-in Helvetica."""
    global _font_name
    if _font_name is None:
        if _DEJAVU.exists():
            pdfmetrics.registerFont(TTFont("DejaVuSans", str(_DEJAVU)))
            _font_name = "DejaVuSans"
        else:
            _font_name = "Helvetica"
    return _font_name


def _sizes(pdf: pikepdf.Pdf) -> list[tuple[float, float]]:
    out = []
    for p in pdf.pages:
        x0, y0, x1, y1 = (float(v) for v in p.mediabox)
        out.append((abs(x1 - x0), abs(y1 - y0)))
    return out


def build_overlay(sizes, draw) -> pikepdf.Pdf:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i, (w, h) in enumerate(sizes):
        c.setPageSize((w, h))
        draw(c, i, w, h)
        c.showPage()
    c.save()
    buf.seek(0)
    return pikepdf.open(buf)


def _label(fmt: str, number: int, total: int) -> str:
    if fmt == "page-n":
        return f"Page {number}"
    if fmt == "n-of-total":
        return f"{number} / {total}"
    return str(number)


def _page_numbers(files, out_dir, opts, progress):
    out = out_dir / "numbered.pdf"
    with pdfio.open_pdf(files[0]) as pdf, contextlib.ExitStack() as stack:
        n = len(pdf.pages)
        chosen = set(pages.resolve(opts["pages"], n)) if opts["pages"] else set(range(n))
        size, pos, fmt, start = opts["size"], opts["position"], opts["format"], opts["start"]
        top = pos.startswith("top")

        def draw(c, i, w, h):
            if i not in chosen:
                return
            c.setFont(font(), size)
            y = h - 20 - size if top else 20
            text = _label(fmt, start + i, n)
            if pos.endswith("center"):
                c.drawCentredString(w / 2, y, text)
            elif pos.endswith("right"):
                c.drawRightString(w - 20, y, text)
            else:
                c.drawString(20, y, text)

        overlay = stack.enter_context(build_overlay(_sizes(pdf), draw))
        warnings = []
        for i, page in enumerate(pdf.pages):
            if i in chosen:
                page.add_overlay(overlay.pages[i])
        if any(int(p.obj.get("/Rotate", 0)) % 360 for p in pdf.pages):
            warnings.append("Some pages are rotated, so their numbers may be placed differently.")
        progress(70)
        pdf.save(out)
    return ToolResult(out, warnings)


def _watermark(files, out_dir, opts, progress):
    out = out_dir / "watermarked.pdf"
    text, angle = opts["text"], int(opts["angle"])
    with pdfio.open_pdf(files[0]) as pdf, contextlib.ExitStack() as stack:
        color, alpha = _COLORS[opts["color"]], opts["opacity"] / 100

        def draw(c, i, w, h):
            size = opts["size"]
            if angle in (45, -45):
                limit = 0.9 * (w * w + h * h) ** 0.5
            elif angle == 0:
                limit = 0.9 * w
            else:
                limit = 0.9 * h
            while size > 4 and pdfmetrics.stringWidth(text, font(), size) > limit:
                size -= 1
            c.saveState()
            c.setFillColorRGB(*color)
            c.setFillAlpha(alpha)
            c.translate(w / 2, h / 2)
            c.rotate(angle)
            c.setFont(font(), size)
            c.drawCentredString(0, -size / 3, text)
            c.restoreState()

        overlay = stack.enter_context(build_overlay(_sizes(pdf), draw))
        for i, page in enumerate(pdf.pages):
            if opts["layer"] == "under":
                page.add_underlay(overlay.pages[i])
            else:
                page.add_overlay(overlay.pages[i])
        progress(70)
        pdf.save(out)
    return ToolResult(out)


def _crop(files, out_dir, opts, progress):
    out = out_dir / "cropped.pdf"
    pct = opts["unit"] == "percent"
    if pct and any(opts[k] > 90 for k in ("top", "right", "bottom", "left")):
        raise ConversionError("Percent margins can be at most 90.")
    with pdfio.open_pdf(files[0]) as pdf:
        for page in pdf.pages:
            x0, y0, x1, y1 = (float(v) for v in page.cropbox)  # effective box: CropBox, else MediaBox
            w, h = x1 - x0, y1 - y0
            if pct:
                t, r, b, l = (opts["top"] * h / 100, opts["right"] * w / 100,
                              opts["bottom"] * h / 100, opts["left"] * w / 100)
            else:
                t, r, b, l = (opts[k] * 72 / 25.4 for k in ("top", "right", "bottom", "left"))
            nw, nh = w - l - r, h - t - b
            if nw <= 0.05 * w or nh <= 0.05 * h:
                raise ConversionError("Those margins would remove the whole page.")
            page.cropbox = [x0 + l, y0 + b, x1 - r, y1 - t]
        pdf.save(out)
    return ToolResult(out, ["Cropping hides the outer area but does not delete it."])


def _protect(files, out_dir, opts, progress):
    out = out_dir / "protected.pdf"
    pw = opts["password"]
    with pdfio.open_pdf(files[0]) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user=pw, owner=pw, R=6))
    return ToolResult(out)


def _unlock(files, out_dir, opts, progress):
    out = out_dir / "unlocked.pdf"
    try:
        pdf = pikepdf.open(files[0], password=opts["password"] or "")
    except pikepdf.PasswordError:
        raise ConversionError(
            "That password is not correct." if opts["password"] else "This PDF needs its password to be opened."
        ) from None
    except (pikepdf.PdfError, OSError, ValueError):
        raise ConversionError(pdfio.NOT_PDF) from None
    with pdf:
        try:
            if len(pdf.pages) > pdfio.MAX_PAGES:
                raise ConversionError(f"This PDF has more than {pdfio.MAX_PAGES} pages, which is too many for this tool.")
        except (pikepdf.PdfError, ValueError):
            raise ConversionError(pdfio.NOT_PDF) from None
        warnings = [] if pdf.is_encrypted else ["This PDF wasn't protected, so nothing was removed."]
        pdf.save(out, encryption=False)
    return ToolResult(out, warnings)


_POSITIONS = ("bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left")

register(ToolSpec(
    id="page-numbers", group="edit", title="Add page numbers", blurb="Number the pages of a PDF.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_page_numbers, suffix="_numbered",
    options=(
        Opt("position", "Position", "select", default="bottom-center", choices=_POSITIONS),
        Opt("format", "Format", "select", default="n", choices=("n", "page-n", "n-of-total"),
            help="3, Page 3 or 3 / 10"),
        Opt("start", "First number", "int", default=1, min=1, max=9999),
        Opt("size", "Font size", "int", default=12, min=8, max=36),
        Opt("pages", "Pages", "pages", default="", help="Leave empty for all pages."),
    ),
))
register(ToolSpec(
    id="watermark", group="edit", title="Add watermark", blurb="Stamp text across every page.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_watermark, suffix="_watermarked",
    options=(
        Opt("text", "Text", "text", required=True, max_len=60),
        Opt("opacity", "Opacity (%)", "int", default=30, min=5, max=100),
        Opt("size", "Size", "int", default=60, min=20, max=200),
        Opt("angle", "Angle", "select", default="45", choices=("0", "45", "90", "-45")),
        Opt("color", "Colour", "select", default="gray", choices=tuple(_COLORS)),
        Opt("layer", "Layer", "select", default="over", choices=("over", "under")),
    ),
))
register(ToolSpec(
    id="crop", group="edit", title="Crop PDF", blurb="Trim margins from every page.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_crop, suffix="_cropped",
    note="Cropping hides the outer area but does not delete it.",
    options=(
        Opt("unit", "Unit", "select", default="mm", choices=("mm", "percent")),
        Opt("top", "Top", "float", default=0, min=0, max=500),
        Opt("right", "Right", "float", default=0, min=0, max=500),
        Opt("bottom", "Bottom", "float", default=0, min=0, max=500),
        Opt("left", "Left", "float", default=0, min=0, max=500),
    ),
))
register(ToolSpec(
    id="protect", group="edit", title="Protect PDF", blurb="Lock a PDF with a password.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_protect, suffix="_protected",
    options=(Opt("password", "Password", "password", required=True),),
))
register(ToolSpec(
    id="unlock", group="edit", title="Unlock PDF", blurb="Remove a PDF's password.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_unlock, suffix="_unlocked",
    options=(Opt("password", "Password", "password", help="Leave empty for files with only editing restrictions."),),
))
