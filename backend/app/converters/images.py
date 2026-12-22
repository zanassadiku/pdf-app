import base64
import functools
import logging
import math
import re
import shutil
import tempfile
import warnings
import xml.parsers.expat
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
MAX_FRAMES_COUNTED = 50  # seeking decodes frames, so keep this small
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


def _bool_option(options: dict, name: str, default: bool) -> bool:
    value = options.get(name, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
    raise ConversionError(f"{name} must be true or false")


_HIGH_DEPTH = ("I;16", "I;16L", "I;16B", "I;16N", "I", "F")


def _to_8bit(im: Image.Image) -> Image.Image:
    """Scale a 16/32-bit image down to 8-bit grey (I;16 maps 0..65535 to 0..255)."""
    if im.mode.startswith("I;16"):
        return im.convert("I").point(lambda v: v * (1 / 256)).convert("L")
    low, high = im.getextrema()
    if not (math.isfinite(low) and math.isfinite(high)):
        return Image.new("L", im.size, 0)  # NaN/inf-only data has no meaningful scale
    span = (high - low) or 1
    return im.point(lambda v: (v - low) * (255 / span)).convert("L")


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
            quality = _int_option(options, "quality", 90, 1, 100)
        with _open(src) as opened:
            icc = opened.info.get("icc_profile")
            frames = _count_frames(opened)
            im = ImageOps.exif_transpose(opened)
            im.load()
            exif = im.getexif()

            if im.mode in ("I;16B", "I;16L", "I;16N"):
                im = im.convert("I").convert("I;16")
            if im.mode in _HIGH_DEPTH:
                keep = (im.mode.startswith("I;16") and dst_fmt in ("png", "tiff")) or (
                    im.mode in ("I", "F") and dst_fmt == "tiff"
                )
                if not keep:
                    im = _to_8bit(im)
                    warnings_out.append("Bit depth reduced to 8-bit.")

            kwargs: dict = {}
            if dst_fmt == "jpg":
                im = _flatten(im)
                # q90 with full colour (4:4:4): looks the same as q95 (SSIM 0.997) at about 40% less size.
                kwargs.update(quality=quality or 90, subsampling=0, optimize=True, progressive=True)
            elif dst_fmt == "heic":
                if im.mode not in ("RGB", "RGBA", "L"):
                    im = im.convert("RGBA" if _has_alpha(im) else "RGB")
            elif im.mode not in ("RGB", "RGBA", "L", "LA", "P", "1") + _HIGH_DEPTH and dst_fmt != "tiff":
                im = im.convert("RGBA" if "A" in im.mode else "RGB")
            if dst_fmt in ("webp", "heic"):
                # Default: high-quality lossy, which looks the same (SSIM >= 0.995) and is far smaller than
                # lossless (a 1.5 MB photo: 285 KB WEBP instead of 2.9 MB). "lossless" stays available.
                lossless = _bool_option(options, "lossless", False)
                if dst_fmt == "webp":
                    if lossless:
                        kwargs.update(lossless=True, quality=100, method=6)
                    else:
                        kwargs.update(quality=quality or 90, method=6)
                elif lossless:
                    kwargs.update(quality=-1, chroma=444)  # 4:4:4 keeps colour detail
                else:
                    kwargs.update(quality=quality or 85)
            elif dst_fmt == "tiff":
                kwargs.update(compression="tiff_adobe_deflate")  # lossless, about half the size of LZW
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
        return []

    return convert


for _s in ("png", "jpg", "webp", "gif"):
    route(_s, "svg")(_embed_in_svg(_s))


def _to_pdf(src_fmt: str) -> ConvertFn:
    @_guard
    def convert(src: Path, dst: Path, options: dict) -> list[str]:
        import img2pdf

        warnings_out: list[str] = []
        source = src
        try:
            with _open(src) as opened:
                frames = _count_frames(opened)
                if frames > 1:
                    warnings_out.append("Only the first frame or page of this image was put in the PDF.")
                if src_fmt != "jpg":
                    # Normalise to a plain PNG (lossless) so img2pdf never re-compresses the pixels.
                    im = ImageOps.exif_transpose(opened)
                    im.load()
                    if im.mode in _HIGH_DEPTH:
                        im = _to_8bit(im)
                        warnings_out.append("Bit depth reduced to 8-bit.")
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


_NO_SIZE = "This SVG has no readable size, so it cannot be converted."
_LENGTH = re.compile(r"^\s*([0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*(px|pt|pc|in|mm|cm|em|ex|%)?\s*$")
_PX_PER_UNIT = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "in": 96.0, "mm": 96 / 25.4, "cm": 96 / 2.54,
                }


class _RootFound(Exception):
    pass


def _svg_root_attrs(src: Path) -> dict[str, str]:
    """Attributes of the root element, read with expat; stops at the first start tag.

    DTD entity declarations are refused so nothing can be expanded.
    """
    found: dict[str, str] = {}

    def start(name: str, attrs: dict) -> None:
        if name.rsplit(":", 1)[-1] != "svg":
            raise ConversionError(_NO_SIZE)
        found.update(attrs)
        raise _RootFound

    def entity(*args) -> None:
        raise ConversionError(_NO_SIZE)

    parser = xml.parsers.expat.ParserCreate()
    parser.StartElementHandler = start
    parser.EntityDeclHandler = entity
    try:
        with src.open("rb") as f:
            while chunk := f.read(65536):
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
    except _RootFound:
        return found
    except xml.parsers.expat.ExpatError as exc:
        log.warning("svg root could not be parsed: %s", exc)
        raise ConversionError(_NO_SIZE) from exc
    raise ConversionError(_NO_SIZE)


def _length(value: str | None) -> tuple[float, str] | None:
    m = _LENGTH.match(value) if value else None
    return (float(m.group(1)), m.group(2) or "") if m else None


def _svg_pixels(src: Path) -> float:
    """Pixel area of the SVG at scale 1 from the root element; refuses if it cannot be determined."""
    attrs = _svg_root_attrs(src)
    vb = None
    if "viewBox" in attrs:
        parts = re.split(r"[\s,]+", attrs["viewBox"].strip())
        try:
            if len(parts) == 4:
                vb = (float(parts[2]), float(parts[3]))
        except ValueError:
            vb = None
        if vb and not (vb[0] > 0 and vb[1] > 0):
            vb = None
    dims: dict[str, float] = {}
    # librsvg resolves em/ex from font-size and CSS can restyle the root, so none of that is trusted.
    if "font-size" in attrs or "style" in attrs:
        raise ConversionError(_NO_SIZE)
    for key in ("width", "height"):
        parsed = _length(attrs.get(key))
        if parsed and parsed[1] in ("em", "ex"):
            raise ConversionError(_NO_SIZE)
        if parsed and parsed[1] == "%" and parsed[0] > 100:
            raise ConversionError(_NO_SIZE)
        if parsed and parsed[1] != "%":
            dims[key] = parsed[0] * _PX_PER_UNIT[parsed[1]]
    if len(dims) == 2:
        width, height = dims["width"], dims["height"]
    elif vb:
        if "width" in dims:
            width, height = dims["width"], dims["width"] * vb[1] / vb[0]
        elif "height" in dims:
            width, height = dims["height"] * vb[0] / vb[1], dims["height"]
        else:
            width, height = vb
    else:
        raise ConversionError(_NO_SIZE)
    if not (width > 0 and height > 0) or width != width or height != height:
        raise ConversionError(_NO_SIZE)
    return width * height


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
    if _svg_pixels(src) * scale * scale > MAX_PIXELS:
        raise ConversionError(_TOO_MANY_PIXELS)
    _rsvg(src, dst, "png", ["-z", str(scale)])
    return []


@route("svg", "pdf")
@_guard
def svg_to_pdf(src: Path, dst: Path, options: dict) -> list[str]:
    _rsvg(src, dst, "pdf", [])
    return []


def _page_size_re(page: int) -> re.Pattern:
    return re.compile(rf"^Page\s+{page}\s+size:\s+([0-9.]+)\s+x\s+([0-9.]+)\s+pts", re.MULTILINE)


@route("pdf", "png")
@_guard
def pdf_to_png(src: Path, dst: Path, options: dict) -> list[str]:
    page = _int_option(options, "page", 1, 1, 100_000)
    dpi = min(_int_option(options, "dpi", 200, 1, 1_000_000), MAX_DPI)
    # Plain pdfinfo first: with -f/-l beyond the page count poppler exits non-zero.
    match = re.search(r"^Pages:\s+(\d+)", run(["pdfinfo", str(src)]).stdout, re.MULTILINE)
    pages = int(match.group(1)) if match else 1
    if not 1 <= page <= pages:
        raise ConversionError(f"Page {page} does not exist (the document has {pages} pages).")
    info = run(["pdfinfo", "-f", str(page), "-l", str(page), str(src)]).stdout
    size = _page_size_re(page).search(info)
    if not size:
        log.warning("pdfinfo reported no size for page %s", page)
        raise ConversionError(_FAILED)
    if float(size.group(1)) * float(size.group(2)) * (dpi / 72) ** 2 > MAX_PIXELS:
        raise ConversionError(_TOO_MANY_PIXELS)
    run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page), "-singlefile",
         str(src), str(dst.with_suffix(""))])
    if not dst.exists():
        log.warning("pdftoppm produced no output file")
        raise ConversionError(_FAILED)
    if pages > 1:
        return [f"Only page {page} of {pages} was converted. Choose another with the 'page' option."]
    return []
