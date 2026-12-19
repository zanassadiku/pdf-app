"""Conversion extras: images-to-pdf, pdf-to-images, html-to-pdf, pdf-to-pdfa."""
import glob
import io
import json
import re
from pathlib import Path

import img2pdf
import pikepdf
from PIL import Image, UnidentifiedImageError

from app import pipeline, registry, tools
from app.converters import images as images_mod
from app.errors import ConversionError
from app.pdftools import imageio, optimize, pages, pdfio
from app.pdftools.spec import Opt, ToolResult, ToolSpec, register

_PAGE_SIZES = {"a4": (595.2756, 841.8898), "letter": (612.0, 792.0)}  # points
MAX_RENDER_PIXELS = 50_000_000
_MAX_TOTAL_PIXELS = 50 * images_mod.MAX_PIXELS  # what 50 single-frame images could already add up to
THUMB_MAX_PAGES = 200
THUMB_WIDTH = 260
_BAD_IMAGE = "We couldn't read one of these images."


def _normalise_images(files: list[Path], out_dir: Path) -> tuple[list[Path], int, int]:
    """One page image per TIFF frame (first frame of an animation): (pages, transparent images, animations)."""
    out: list[Path] = []
    flattened = animated = 0
    pixels = 0
    for i, f in enumerate(files):
        try:
            with Image.open(f) as im:
                as_is = im.format == "JPEG" and im.mode in ("RGB", "L")  # embedded unchanged, never re-encoded
                frames = 1 if as_is else imageio.page_frames(im, pdfio.MAX_PAGES)
                animated += imageio.is_animation(im)
                if len(out) + frames > pdfio.MAX_PAGES:
                    raise ConversionError(f"These images would make more than {pdfio.MAX_PAGES} pages.")
                transparent = False
                for k in range(frames):
                    im.seek(k)
                    pixels += im.width * im.height
                    if im.width * im.height > images_mod.MAX_PIXELS or pixels > _MAX_TOTAL_PIXELS:
                        raise ConversionError("An image has too many pixels to convert.")
                    if as_is:
                        out.append(f)
                        continue
                    page, alpha = imageio.flatten(im)
                    transparent = transparent or alpha
                    p = out_dir / f"norm-{i}-{k}.png"
                    page.save(p)
                    out.append(p)
                flattened += transparent
        except (UnidentifiedImageError, OSError, ValueError, EOFError, Image.DecompressionBombError):
            raise ConversionError(_BAD_IMAGE) from None
    return out, flattened, animated


def _fit_layout(w_px, h_px, ndpi):
    """img2pdf's default "fit" layout, but never below its 3 pt minimum page side (tiny images, e.g. 1x1)."""
    dpi = ndpi
    side = min(w_px / ndpi[0], h_px / ndpi[1]) * 72 if ndpi else None
    if side is not None and side < 3.0:
        k = side / 3.0
        dpi = (ndpi[0] * k, ndpi[1] * k)
    return img2pdf.default_layout_fun(w_px, h_px, dpi)


def _images_to_pdf(files, out_dir, opts, progress):
    paths, flattened, animated = _normalise_images(files, out_dir)
    progress(30)
    out = out_dir / "images.pdf"
    try:
        if opts["page_size"] == "fit":
            out.write_bytes(img2pdf.convert([str(p) for p in paths], layout_fun=_fit_layout, rotation=img2pdf.Rotation.ifvalid))
        else:
            base = _PAGE_SIZES[opts["page_size"]]
            m = img2pdf.mm_to_pt(opts["margin"])
            merged = pikepdf.new()
            for p in paths:
                with Image.open(p) as im:
                    landscape = im.width > im.height
                orient = opts["orientation"]
                if orient == "auto":
                    orient = "landscape" if landscape else "portrait"
                size = tuple(sorted(base, reverse=(orient == "landscape")))
                layout = img2pdf.get_layout_fun(size, border=(m, m), fit=img2pdf.FitMode.into)
                data = img2pdf.convert(str(p), layout_fun=layout, rotation=img2pdf.Rotation.ifvalid)
                with pikepdf.open(io.BytesIO(data)) as part:
                    merged.pages.extend(part.pages)
            merged.save(out)
            merged.close()
    except ConversionError:
        raise
    except (img2pdf.ImageOpenError, ValueError, OSError, pikepdf.PdfError, TypeError):
        raise ConversionError(_BAD_IMAGE) from None
    warnings = []
    if flattened:
        noun = "image had" if flattened == 1 else "images had"
        warnings.append(f"{flattened} {noun} transparency, which was replaced with white.")
    if animated:
        warnings.append("Only the first frame of an animated image was used.")
    return ToolResult(out, warnings)


def _pdf_to_images(files, out_dir, opts, progress):
    src = files[0]
    dpi, fmt = opts["dpi"], opts["format"]
    with pdfio.open_pdf(src) as pdf:
        total = len(pdf.pages)
        sizes = []
        for page in pdf.pages:
            box = [float(v) for v in page.cropbox]
            sizes.append((abs(box[2] - box[0]), abs(box[3] - box[1])))
    spec_text = (opts.get("pages") or "").strip()
    try:
        idx = pages.resolve(spec_text, total) if spec_text else list(range(total))
    except pages.PageSpecError as exc:
        raise ConversionError(str(exc)) from None
    for i in idx:
        w, h = sizes[i]
        if (w / 72 * dpi) * (h / 72 * dpi) > MAX_RENDER_PIXELS:
            raise ConversionError("A page is too large to render at this resolution. Lower the DPI.")
    ext = "png" if fmt == "png" else "jpg"
    flag = "-png" if fmt == "png" else "-jpeg"
    made: list[tuple[Path, str]] = []
    for n, i in enumerate(idx):
        prefix = out_dir / f"render-{n}"
        # -cropbox: render the visible area, which is also what the pixel guard above measured
        cmd = ["pdftoppm", "-cropbox", "-r", str(dpi), "-f", str(i + 1), "-l", str(i + 1), "-singlefile", flag]
        if fmt == "jpg":
            cmd += ["-jpegopt", "quality=92"]
        tools.run(cmd + [str(src), str(prefix)])
        produced = prefix.with_name(prefix.name + "." + ext)
        if not produced.exists():
            raise ConversionError("We couldn't render this PDF.")
        made.append((produced, f"page-{i + 1:04d}.{ext}"))
        progress(int(90 * (n + 1) / len(idx)))
    if len(made) == 1:
        out = out_dir / f"page.{ext}"
        made[0][0].replace(out)
        return ToolResult(out)
    out = pdfio.make_zip(made, out_dir / "pages.zip")
    for p, _ in made:
        p.unlink(missing_ok=True)
    return ToolResult(out)


def _thumbnails(files, out_dir, opts, progress):
    src = files[0]
    with pdfio.open_pdf(src) as pdf:
        total = len(pdf.pages)
        boxes = []
        for page in list(pdf.pages)[:THUMB_MAX_PAGES]:
            box = [float(v) for v in page.cropbox]
            boxes.append((abs(box[2] - box[0]), abs(box[3] - box[1])))
    count = min(total, THUMB_MAX_PAGES)
    for w, h in boxes:
        if w <= 0 or h <= 0 or THUMB_WIDTH * (THUMB_WIDTH * h / w) > MAX_RENDER_PIXELS:
            raise ConversionError("A page is too large to render.")
    progress(10)
    tools.run([
        "pdftoppm", "-cropbox", "-scale-to-x", str(THUMB_WIDTH), "-scale-to-y", "-1", "-f", "1", "-l", str(count),
        "-png", str(src), str(out_dir / "t"),
    ])
    found = []
    for f in glob.glob(str(out_dir / "t-*.png")):
        m = re.fullmatch(r"t-(\d+)\.png", Path(f).name)
        if m:
            found.append((int(m.group(1)), Path(f)))
    found.sort()
    if len(found) != count:
        raise ConversionError("We couldn't render this PDF.")
    for n, f in found:
        f.replace(out_dir / f"p-{n:04d}.png")
    meta = {"page_count": total, "rendered": count}
    out = out_dir / "pages.json"
    out.write_text(json.dumps(meta), encoding="utf-8")
    return ToolResult(out, meta=meta)


def _html_to_pdf(files, out_dir, opts, progress):
    if "pdf" not in registry.targets_for("html"):
        raise ConversionError("HTML to PDF isn't available on this server.")
    res = pipeline.convert_file(files[0], "html", "pdf", out_dir, {}, on_progress=progress)
    return ToolResult(res.path, list(res.warnings))


def _icc_profile() -> str:
    for pattern in ("/usr/share/ghostscript/*/iccprofiles/default_rgb.icc", "/usr/share/color/icc/ghostscript/*.icc"):
        found = sorted(glob.glob(pattern))
        if found:
            return found[0]
    raise ConversionError("PDF/A conversion isn't available on this server.")


_PDFA_DEF = """%!
/ICCProfile ({icc}) def
[/_objdef {{icc_PDFA}} /type /stream /OBJ pdfmark
[{{icc_PDFA}} <</N 3>> /PUT pdfmark
[{{icc_PDFA}} ICCProfile (r) file /PUT pdfmark
[/_objdef {{OutputIntent_PDFA}} /type /dict /OBJ pdfmark
[{{OutputIntent_PDFA}} <<
  /Type /OutputIntent
  /S /GTS_PDFA1
  /DestOutputProfile {{icc_PDFA}}
  /OutputConditionIdentifier (sRGB)
  /RegistryName (http://www.color.org)
  /Info (sRGB)
>> /PUT pdfmark
[{{Catalog}} <</OutputIntents [ {{OutputIntent_PDFA}} ]>> /PUT pdfmark
"""


def _pdf_to_pdfa(files, out_dir, opts, progress):
    src = files[0]
    with pdfio.open_pdf(src) as pdf:
        total = len(pdf.pages)
    icc = _icc_profile()
    def_ps = out_dir / "PDFA_def.ps"
    def_ps.write_text(_PDFA_DEF.format(icc=icc.replace("\\", "/")), encoding="ascii")
    out = out_dir / "pdfa.pdf"
    progress(20)
    try:
        log = optimize.gs(src, out, [
            "-dPDFA=2", "-dPDFACompatibilityPolicy=1", "-sColorConversionStrategy=RGB",
            "-sProcessColorModel=DeviceRGB", f"--permit-file-read={icc}",
        ], prefix_args=[str(def_ps)])
        if not out.exists():
            raise ConversionError("We couldn't convert this PDF to PDF/A.")
        with pikepdf.open(out) as pdf:
            part = pdf.open_metadata().get("pdfaid:part")
            pages_out = len(pdf.pages)
        if part != "2" or pages_out != total:  # Ghostscript can skip a broken page and still exit 0
            raise ConversionError("We couldn't convert this PDF to PDF/A.")
    except (pikepdf.PdfError, OSError, ValueError, KeyError):
        raise ConversionError("We couldn't convert this PDF to PDF/A.") from None
    finally:
        def_ps.unlink(missing_ok=True)
    warnings = ["Converted with Ghostscript; not independently validated against PDF/A."]
    if optimize.gs_had_trouble(log):
        warnings.append(optimize.GS_TROUBLE)
    return ToolResult(out, warnings)


register(ToolSpec(
    id="images-to-pdf", group="convert", title="Images to PDF", blurb="Combine pictures into one PDF.",
    accepts=("image",), min_files=1, max_files=50, ordered=True, output="pdf", run=_images_to_pdf, stem="images",
    options=(
        Opt("page_size", "Page size", "select", default="fit", choices=("fit", "a4", "letter")),
        Opt("margin", "Margin (mm)", "int", default=0, min=0, max=50),
        Opt("orientation", "Orientation", "select", default="auto", choices=("auto", "portrait", "landscape")),
    ),
))
register(ToolSpec(
    id="pdf-to-images", group="convert", title="PDF to images", blurb="Turn pages into PNG or JPG pictures.",
    accepts=("pdf",), min_files=1, max_files=1, output="zip", run=_pdf_to_images,
    note="Pages are rendered as pictures.",
    options=(
        Opt("format", "Format", "select", default="png", choices=("png", "jpg")),
        Opt("dpi", "Resolution (DPI)", "int", default=150, min=72, max=300),
        Opt("pages", "Pages", "pages", default="", help="Leave empty for all pages."),
    ),
))
register(ToolSpec(
    id="html-to-pdf", group="convert", title="HTML to PDF", blurb="Turn a web page file into a PDF.",
    accepts=("html",), min_files=1, max_files=1, output="pdf", run=_html_to_pdf, suffix="",
))
register(ToolSpec(
    id="pdf-to-pdfa", group="convert", title="PDF to PDF/A", blurb="Make an archive-ready PDF/A copy.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_pdf_to_pdfa, suffix="_pdfa",
    note="The file is rewritten to the PDF/A-2b archive standard.",
))
register(ToolSpec(
    id="thumbnails", group="organize", title="Page thumbnails", blurb="Small previews of each page.",
    accepts=("pdf",), min_files=1, max_files=1, output="json", run=_thumbnails, hidden=True,
))
