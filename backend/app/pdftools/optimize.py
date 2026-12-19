"""Optimize tools: compress (Ghostscript), repair (pikepdf, Ghostscript fallback), OCR (ocrmypdf)."""
import shutil
from collections.abc import Sequence
from pathlib import Path

import img2pdf
import pikepdf
from PIL import Image, UnidentifiedImageError

from app import tools
from app.errors import ConversionError
from app.pdftools import imageio, pdfio
from app.pdftools.spec import Opt, ToolResult, ToolSpec, register

OCR_MAX_PAGES = 300
_LEVELS = {"low": "/printer", "recommended": "/ebook", "extreme": "/screen"}
_OCR_NATIVE = {"PNG", "JPEG", "TIFF"}
_OCR_IMAGE_MAX_PIXELS = 100_000_000
_OCR_TOTAL_MAX_PIXELS = 4 * _OCR_IMAGE_MAX_PIXELS  # a multi-page TIFF's frames together


def gs(src: Path, dst: Path, extra: Sequence[str] = (), prefix_args: Sequence[str] = ()) -> str:
    """Ghostscript pdfwrite. -dSAFER always; prefix_args go before the input, which is last."""
    proc = tools.run(["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite",
               f"-sOutputFile={dst}", *extra, *prefix_args, str(src)])
    return (proc.stdout or "") + (proc.stderr or "")  # Ghostscript exits 0 even when it read nothing


GS_TROUBLE = "Ghostscript reported problems with this file; check the result."


def gs_had_trouble(log: str) -> bool:
    """Ghostscript exits 0 after recoverable errors; its log is the only sign the output may be wrong."""
    return "**** Error" in log or "Output may be incorrect" in log


def _page_count(path: Path) -> int | None:
    try:
        with pikepdf.open(path) as pdf:
            return len(pdf.pages)
    except (pikepdf.PdfError, OSError, ValueError):
        return None


def _compress(files, out_dir, opts, progress):
    src = files[0]
    with pdfio.open_pdf(src) as pdf:  # friendly errors for damaged/encrypted input
        total = len(pdf.pages)
    out = out_dir / "compressed.pdf"
    progress(20)
    log = gs(src, out, ["-dCompatibilityLevel=1.5", f"-dPDFSETTINGS={_LEVELS[opts['level']]}"])
    before = src.stat().st_size
    if _page_count(out) != total:  # Ghostscript can skip a broken page and still exit 0
        shutil.copyfile(src, out)
        return ToolResult(out, ["We couldn't compress every page safely, so the file was left as it is."],
                          {"before": before, "after": before})
    after = out.stat().st_size
    warnings: list[str] = []
    if after >= before:
        shutil.copyfile(src, out)
        after = before
        warnings.append("This file was already well compressed, so it was left as it is.")
    elif gs_had_trouble(log):
        warnings.append(GS_TROUBLE)
    return ToolResult(out, warnings, {"before": before, "after": after})


def _require_pages(path: Path) -> None:
    with pdfio.open_pdf(path) as pdf:
        if not len(pdf.pages):
            raise ConversionError("empty result")


_REBUILT = "The file was rebuilt; check that all pages are present."


def _repair(files, out_dir, opts, progress):
    out = out_dir / "repaired.pdf"
    try:
        with pikepdf.open(files[0]) as pdf:  # pikepdf reconstructs a broken xref automatically
            pdf.save(out)
        _require_pages(out)
        return ToolResult(out, [_REBUILT])  # recovery can silently drop unreadable pages
    except (pikepdf.PdfError, OSError, ValueError, ConversionError):
        out.unlink(missing_ok=True)
    try:
        log = gs(files[0], out, ["-dCompatibilityLevel=1.5"])
        if "No pages will be processed" in log or "Couldn't initialise file" in log:
            raise ConversionError("nothing recovered")
        _require_pages(out)
        return ToolResult(out, [_REBUILT, "Some formatting may have changed."])
    except ConversionError:
        raise ConversionError("We couldn't repair this PDF.") from None


def _normalise_image(src: Path, out_dir: Path) -> tuple[Path, bool]:
    """Input ocrmypdf reads reliably, and whether it is a PDF.

    A single PNG/JPEG/TIFF frame goes as is; anything else is re-encoded as PNG, alpha on white. A multi-page TIFF
    becomes a PDF with one page per frame (ocrmypdf reads only one image), within the OCR page cap.
    """
    try:
        with Image.open(src) as im:
            frames = imageio.page_frames(im, OCR_MAX_PAGES)
            if frames > OCR_MAX_PAGES:
                raise ConversionError(f"OCR is limited to {OCR_MAX_PAGES} pages per file.")
            pixels = 0
            pngs: list[Path] = []
            for k in range(frames):
                im.seek(k)
                pixels += im.width * im.height
                if im.width * im.height > _OCR_IMAGE_MAX_PIXELS or pixels > _OCR_TOTAL_MAX_PIXELS:
                    raise ConversionError("This image is too large to OCR.")
                if frames == 1 and im.format in _OCR_NATIVE and im.mode in ("1", "L", "RGB", "CMYK"):
                    return src, False
                flat, _ = imageio.flatten(im)
                dst = out_dir / f"ocr-input-{k}.png"
                flat.save(dst, dpi=(300, 300))
                pngs.append(dst)
    except (UnidentifiedImageError, OSError, ValueError, EOFError, Image.DecompressionBombError):
        raise ConversionError("We couldn't read this image.") from None
    if len(pngs) == 1:
        return pngs[0], False
    pdf = out_dir / "ocr-input.pdf"
    try:
        pdf.write_bytes(img2pdf.convert([str(p) for p in pngs]))
    except (img2pdf.ImageOpenError, ValueError, OSError):
        raise ConversionError("We couldn't read this image.") from None
    finally:
        for p in pngs:
            p.unlink(missing_ok=True)
    return pdf, True


def _ocr(files, out_dir, opts, progress):
    src = files[0]
    with open(src, "rb") as fh:
        is_pdf = fh.read(1024).lstrip().startswith(b"%PDF")
    if is_pdf:
        with pdfio.open_pdf(src) as pdf:
            if len(pdf.pages) > OCR_MAX_PAGES:
                raise ConversionError(f"OCR is limited to {OCR_MAX_PAGES} pages per file.")
    else:
        src, is_pdf = _normalise_image(src, out_dir)
    out = out_dir / "ocr.pdf"
    cmd = ["ocrmypdf", "--skip-text", "--output-type", "pdf", "-l", opts["language"], "--jobs", "2"]
    if opts["deskew"]:
        cmd.append("--deskew")
    if not is_pdf:
        cmd += ["--image-dpi", "300"]
    progress(15)
    tools.run(cmd + [str(src), str(out)], timeout=1200)
    return ToolResult(out)


register(ToolSpec(
    id="compress", group="optimize", title="Compress PDF", blurb="Make the file smaller.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_compress, suffix="_compressed",
    note=("Compression re-encodes images, so quality can drop at stronger levels. "
          "It can also flatten fillable forms and drop accessibility tags."),
    options=(Opt("level", "Compression", "select", default="recommended", choices=("low", "recommended", "extreme")),),
))
register(ToolSpec(
    id="repair", group="optimize", title="Repair PDF", blurb="Recover a damaged PDF.",
    accepts=("pdf",), min_files=1, max_files=1, output="pdf", run=_repair, suffix="_repaired",
    note="Repair rebuilds the file from what can still be read, so damaged pages may be missing.",
))
register(ToolSpec(
    id="ocr", group="optimize", title="OCR PDF", blurb="Make scans searchable and selectable.",
    accepts=("pdf", "image"), min_files=1, max_files=1, output="pdf", run=_ocr, suffix="_ocr",
    note="OCR re-writes scanned pages; text-only PDFs are unchanged.",
    options=(
        Opt("language", "Language", "select", default="eng", choices=("eng", "deu", "fra", "spa", "ita", "por", "nld")),
        Opt("deskew", "Straighten pages", "bool", default=False),
    ),
))
