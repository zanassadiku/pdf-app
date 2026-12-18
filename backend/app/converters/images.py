import base64
import functools
import logging
import re
import shutil
import tempfile
import warnings
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from app.errors import ConversionError
from app.formats import FORMATS
from app.registry import ConvertFn, route
from app.tools import run

log = logging.getLogger(__name__)

pillow_heif.register_heif_opener()

MAX_IMAGE_BYTES = 100 * 1024 * 1024
MAX_PIXELS = 50_000_000  # ~7000x7000; an RGBA frame of this size is ~200MB
MAX_FRAMES_COUNTED = 500
MAX_DPI = 600

# Pillow warns above this and raises above twice this; _guard turns both into ConversionError.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

_TOO_BIG = "This file is too large to convert."
_TOO_MANY_PIXELS = "This image has too many pixels to convert."
_UNREADABLE = "This file could not be read as an image."
_FAILED = "The image could not be converted."

_RASTER = ["png", "jpg", "webp", "tiff", "gif", "heic"]
_PIL_FORMAT = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP", "tiff": "TIFF", "gif": "GIF", "heic": "HEIF"}


def _guard(fn: ConvertFn) -> ConvertFn:
    """Cap input size, bound decompression bombs and turn any unexpected failure into a friendly error."""

    @functools.wraps(fn)
    def wrapper(src: Path, dst: Path, options: dict) -> list[str]:
        try:
            size = src.stat().st_size
        except OSError as exc:
            log.warning("could not stat input: %s", exc)
            raise ConversionError(_FAILED) from exc
        if size > MAX_IMAGE_BYTES:
            raise ConversionError(_TOO_BIG)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                return fn(src, dst, options)
        except ConversionError:
            raise
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            log.warning("decompression bomb rejected: %s", exc)
            raise ConversionError(_TOO_MANY_PIXELS) from exc
        except Exception as exc:  # noqa: BLE001 - hostile input must never leak raw exceptions
            log.warning("image conversion failed: %s: %s", type(exc).__name__, exc)
            raise ConversionError(_FAILED) from exc

    return wrapper


def _check_pixels(im: Image.Image) -> None:
    if im.width * im.height > MAX_PIXELS:
        raise ConversionError(_TOO_MANY_PIXELS)


def _open(src: Path) -> Image.Image:
    try:
        im = Image.open(src)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, (Image.DecompressionBombError, Image.DecompressionBombWarning)):
            raise
        log.warning("could not open image: %s: %s", type(exc).__name__, exc)
        raise ConversionError(_UNREADABLE) from exc
    try:
        _check_pixels(im)
    except ConversionError:
        im.close()
        raise
    return im


def _count_frames(im: Image.Image) -> int:
    """Number of frames, counting at most MAX_FRAMES_COUNTED (so hostile animations stay cheap)."""
    count = 1
    try:
        while count < MAX_FRAMES_COUNTED + 1:
            im.seek(count)
            count += 1
    except EOFError:
        pass
    im.seek(0)
    return count


def _int_option(options: dict, name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(options.get(name, default))
    except (TypeError, ValueError) as exc:
        raise ConversionError(f"{name} must be a whole number") from exc
    if not low <= value <= high:
        raise ConversionError(f"{name} must be between {low} and {high}")
    return value


def _has_alpha(im: Image.Image) -> bool:
    return im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)


def _flatten(im: Image.Image) -> Image.Image:
    """Return an RGB (or L) image with transparency filled with white."""
    if _has_alpha(im):
        rgba = im.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return im if im.mode in ("RGB", "L") else im.convert("RGB")


def _raster(src_fmt: str, dst_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        warnings_out: list[str] = []
        quality = None
        if dst_fmt in ("jpg", "webp", "heic") and "quality" in options:
            quality = _int_option(options, "quality", 95, 1, 100)
        with _open(src) as opened:
            icc = opened.info.get("icc_profile")
            frames = _count_frames(opened)
            im = ImageOps.exif_transpose(opened)
            im.load()
            exif = im.getexif()

            kwargs: dict = {}
            if dst_fmt == "jpg":
                had_alpha = _has_alpha(im)
                im = _flatten(im)
                if had_alpha:
                    warnings_out.append("JPG has no transparency: transparent areas were filled with white.")
                kwargs.update(quality=quality or 95, subsampling=0, optimize=True)
            elif dst_fmt == "heic":
                if im.mode not in ("RGB", "RGBA", "L"):
                    im = im.convert("RGBA" if _has_alpha(im) else "RGB")
            elif im.mode not in ("RGB", "RGBA", "L", "LA", "P", "1") and dst_fmt != "tiff":
                im = im.convert("RGBA" if "A" in im.mode else "RGB")
            if dst_fmt in ("webp", "heic"):
                lossless = bool(options.get("lossless", True))
                if dst_fmt == "webp":
                    kwargs.update(lossless=lossless, quality=quality or (100 if lossless else 90))
                else:
                    kwargs.update(quality=-1 if lossless else (quality or 90))
            elif dst_fmt == "tiff":
                kwargs.update(compression="tiff_lzw")
            if len(exif) and dst_fmt in ("jpg", "png", "webp", "heic"):
                kwargs["exif"] = exif.tobytes()
            if icc and dst_fmt in ("jpg", "png", "webp", "tiff", "heic"):
                kwargs["icc_profile"] = icc

            if frames > MAX_FRAMES_COUNTED:
                warnings_out.append(f"Only the first of more than {MAX_FRAMES_COUNTED} frames was converted.")
            elif frames > 1:
                warnings_out.append(f"Only the first of {frames} frames was converted.")
            im.save(dst, format=_PIL_FORMAT[dst_fmt], **kwargs)
        return warnings_out

    return convert


for _s in _RASTER:
    for _d in _RASTER:
        if _s != _d:
            route(_s, _d)(_raster(_s, _d))


def _embed_in_svg(src_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        with _open(src) as im:
            width, height = im.size
        mime = FORMATS[src_fmt].mime
        # Stream the base64 so a large picture is never held in memory three times over.
        with src.open("rb") as fin, dst.open("w", encoding="utf-8") as fout:
            fout.write(
                '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
                f'<image width="{width}" height="{height}" xlink:href="data:{mime};base64,'
            )
            while chunk := fin.read(3 * 1024 * 256):  # multiple of 3 keeps base64 padding correct
                fout.write(base64.b64encode(chunk).decode("ascii"))
            fout.write('"/></svg>')
        return ["The picture is embedded in the SVG, not converted to vector shapes."]

    return convert


for _s in ("png", "jpg", "webp", "gif"):
    route(_s, "svg")(_embed_in_svg(_s))


def _to_pdf(src_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        import img2pdf

        warnings_out: list[str] = []
        source = src
        with _open(src) as opened:
            if src_fmt != "jpg":
                # Normalise to a plain PNG (lossless) so img2pdf never re-compresses the pixels.
                im = ImageOps.exif_transpose(opened)
                im.load()
                if _has_alpha(im):
                    warnings_out.append("Transparent areas were filled with white.")
                source = dst.with_name(dst.stem + "_norm.png")
                _flatten(im).save(source, format="PNG")
        try:
            dst.write_bytes(img2pdf.convert(str(source)))
        except Exception as exc:  # noqa: BLE001 - img2pdf raises plain Exception subclasses
            log.warning("img2pdf failed: %s: %s", type(exc).__name__, exc)
            raise ConversionError("Could not build a PDF from this image.") from exc
        finally:
            if source != src:
                source.unlink(missing_ok=True)
        return warnings_out

    return convert


for _s in _RASTER:
    route(_s, "pdf")(_to_pdf(_s))


_SVG_LENGTH = re.compile(r"""\b(width|height)\s*=\s*["']\s*([0-9.]+)\s*(px|pt|)\s*["']""")
_SVG_VIEWBOX = re.compile(r"""viewBox\s*=\s*["']\s*[-0-9.eE]+[\s,]+[-0-9.eE]+[\s,]+([0-9.]+)[\s,]+([0-9.]+)\s*["']""")


def _svg_pixels(src: Path) -> float | None:
    """Best-effort pixel area of the SVG at scale 1, read from the root tag; None if unknown."""
    with src.open("rb") as f:
        head = f.read(8192).decode("utf-8", errors="ignore")
    tag = re.search(r"<svg\b[^>]*>", head, re.IGNORECASE | re.DOTALL)
    if not tag:
        return None
    text = tag.group(0)
    dims = {m.group(1): float(m.group(2)) * (4 / 3 if m.group(3) == "pt" else 1)
            for m in _SVG_LENGTH.finditer(text) if m.group(2).replace(".", "", 1).isdigit()}
    if "width" in dims and "height" in dims:
        return dims["width"] * dims["height"]
    vb = _SVG_VIEWBOX.search(text)
    if vb:
        try:
            return float(vb.group(1)) * float(vb.group(2))
        except ValueError:
            return None
    return None


def _rsvg(src: Path, dst: Path, fmt: str, extra: list[str]) -> None:
    # librsvg only resolves external references inside the SVG's own directory and never fetches
    # URLs, so render from a private directory that holds nothing but this one file. (-u/--unlimited,
    # which lifts the XML size limits, is deliberately not passed.)
    workdir = Path(tempfile.mkdtemp(prefix="svg-"))
    try:
        isolated = workdir / "input.svg"
        shutil.copyfile(src, isolated)
        run(["rsvg-convert", "-f", fmt, *extra, "-o", str(dst), str(isolated)])
    except OSError as exc:
        log.warning("svg file handling failed: %s", exc)
        raise ConversionError(_FAILED) from exc
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    if not dst.exists():
        log.warning("rsvg-convert produced no output file")
        raise ConversionError(_FAILED)


@route("svg", "png")
@_guard
def svg_to_png(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        scale = float(options.get("scale", 2))
    except (TypeError, ValueError) as exc:
        raise ConversionError("scale must be a number") from exc
    if not 0 < scale <= 8:
        raise ConversionError("scale must be between 0 and 8")
    area = _svg_pixels(src)
    if area is not None and area * scale * scale > MAX_PIXELS:
        raise ConversionError(_TOO_MANY_PIXELS)
    _rsvg(src, dst, "png", ["-z", str(scale)])
    return []


@route("svg", "pdf")
@_guard
def svg_to_pdf(src: Path, dst: Path, options: dict) -> list[str]:
    _rsvg(src, dst, "pdf", [])
    return []


_PAGE_SIZE = re.compile(r"^Page size:\s+([0-9.]+)\s+x\s+([0-9.]+)\s+pts", re.MULTILINE)


@route("pdf", "png")
@_guard
def pdf_to_png(src: Path, dst: Path, options: dict) -> list[str]:
    page = _int_option(options, "page", 1, 1, 100_000)
    dpi = min(_int_option(options, "dpi", 200, 1, 1_000_000), MAX_DPI)
    info = run(["pdfinfo", str(src)]).stdout
    match = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
    pages = int(match.group(1)) if match else 1
    if not 1 <= page <= pages:
        raise ConversionError(f"Page {page} does not exist (the document has {pages} pages).")
    size = _PAGE_SIZE.search(info)
    if size and float(size.group(1)) * float(size.group(2)) * (dpi / 72) ** 2 > MAX_PIXELS:
        raise ConversionError(_TOO_MANY_PIXELS)
    run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page), "-singlefile",
         str(src), str(dst.with_suffix(""))])
    if not dst.exists():
        log.warning("pdftoppm produced no output file")
        raise ConversionError(_FAILED)
    if pages > 1:
        return [f"Only page {page} of {pages} was converted. Choose another with the 'page' option."]
    return []
