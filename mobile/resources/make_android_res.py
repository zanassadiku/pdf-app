"""Regenerate the Android launcher icons and splash images from the web app icons.

Sources (copied from web/public/icons): icon.png (rounded square), icon-maskable.png (full bleed).
Run from mobile/:  python resources/make_android_res.py   (needs Pillow; one-off, not part of the build)
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
RES = HERE.parent / 'android' / 'app' / 'src' / 'main' / 'res'
PAPER = (0x0B, 0x0F, 0x14, 255)  # dark --paper, also the splash background in capacitor.config.ts

DENSITIES = {'mdpi': 1, 'hdpi': 1.5, 'xhdpi': 2, 'xxhdpi': 3, 'xxxhdpi': 4}
SPLASH = {  # portrait (w, h); landscape is the transpose
    'mdpi': (320, 480), 'hdpi': (480, 800), 'xhdpi': (720, 1280), 'xxhdpi': (960, 1600), 'xxxhdpi': (1280, 1920),
}

icon = Image.open(HERE / 'icon.png').convert('RGBA')
maskable = Image.open(HERE / 'icon-maskable.png').convert('RGBA')


def resized(img: Image.Image, px: int) -> Image.Image:
    return img.resize((px, px), Image.LANCZOS)


def round_icon(px: int) -> Image.Image:
    big = resized(maskable, px * 4)
    mask = Image.new('L', big.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big.width - 1, big.height - 1), fill=255)
    out = Image.new('RGBA', big.size, (0, 0, 0, 0))
    out.paste(big, (0, 0), mask)
    return out.resize((px, px), Image.LANCZOS)


def splash(w: int, h: int) -> Image.Image:
    out = Image.new('RGBA', (w, h), PAPER)
    side = int(min(w, h) * 0.3)
    out.alpha_composite(resized(icon, side), ((w - side) // 2, (h - side) // 2))
    return out.convert('RGB')


for name, k in DENSITIES.items():
    d = RES / f'mipmap-{name}'
    resized(icon, round(48 * k)).save(d / 'ic_launcher.png')
    round_icon(round(48 * k)).save(d / 'ic_launcher_round.png')
    # Adaptive icon foreground layer is 108dp; the maskable art keeps the glyph inside the 66dp safe zone.
    resized(maskable, round(108 * k)).save(d / 'ic_launcher_foreground.png')
    w, h = SPLASH[name]
    splash(w, h).save(RES / f'drawable-port-{name}' / 'splash.png')
    splash(h, w).save(RES / f'drawable-land-{name}' / 'splash.png')
splash(480, 320).save(RES / 'drawable' / 'splash.png')
print('android icons and splash written to', RES)
