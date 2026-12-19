"""Image frames for the PDF tools: a multi-page TIFF is pages; flattened frames are 8-bit RGB on white."""
from PIL import Image

from app.converters import images as images_mod

# Only TIFF frames are pages. GIF, WebP, APNG and MPO frames are animation or previews, so only the first is used.
PAGED_FORMATS = frozenset({"TIFF"})


def page_frames(im: Image.Image, limit: int) -> int:
    """How many frames of `im` are pages (1 for animations), counting at most limit + 1."""
    if im.format not in PAGED_FORMATS:
        return 1
    count = 1
    try:
        while count <= limit:
            im.seek(count)
            count += 1
    except EOFError:
        pass
    im.seek(0)
    return count


def is_animation(im: Image.Image) -> bool:
    return im.format not in PAGED_FORMATS and bool(getattr(im, "is_animated", False))


def flatten(frame: Image.Image) -> tuple[Image.Image, bool]:
    """The current frame as RGB with transparency on white, and whether it had any transparency.

    16/32-bit greyscale is scaled to 8-bit (a plain convert would clip it to white). Raises ValueError for modes
    Pillow cannot convert; callers turn that into their friendly error.
    """
    if frame.mode in images_mod._HIGH_DEPTH:
        frame = images_mod._to_8bit(frame)
    rgba = frame.convert("RGBA")
    alpha = rgba.getchannel("A")
    bg = Image.new("RGB", rgba.size, "white")
    bg.paste(rgba, mask=alpha)
    return bg, alpha.getextrema()[0] < 255
