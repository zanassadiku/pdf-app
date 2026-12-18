"""One-off generator for the PNG app icons: a berry square with a serif C. Output is committed."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "public" / "icons"
BERRY, PAPER = (142, 47, 92), (251, 244, 241)
FONTS = ["georgia.ttf", "Georgia.ttf", "DejaVuSerif.ttf", "LiberationSerif-Regular.ttf"]


def font(size):
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def icon(size, rounded, glyph_ratio):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if rounded:
        d.rounded_rectangle((0, 0, size, size), radius=size * 96 // 512, fill=BERRY)
    else:
        d.rectangle((0, 0, size, size), fill=BERRY)  # full bleed (maskable / apple-touch)
    f = font(int(size * glyph_ratio))
    d.text((size / 2, size / 2), "C", font=f, fill=PAPER, anchor="mm")
    return img


OUT.mkdir(parents=True, exist_ok=True)
icon(192, True, 0.62).save(OUT / "icon-192.png")
icon(512, True, 0.62).save(OUT / "icon-512.png")
icon(512, False, 0.50).save(OUT / "icon-maskable-512.png")  # glyph inside the maskable safe zone
icon(180, False, 0.55).convert("RGB").save(OUT / "apple-touch-icon.png")
