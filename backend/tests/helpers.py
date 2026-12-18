import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image


def needs(tool: str):
    return pytest.mark.skipif(shutil.which(tool) is None, reason=f"{tool} is not installed")


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def make_image(path: Path, mode: str = "RGB", size=(32, 24)) -> Path:
    im = Image.new(mode, size)
    px = im.load()
    for x in range(size[0]):
        for y in range(size[1]):
            rgb = (x * 8 % 256, y * 10 % 256, (x + y) * 5 % 256)
            px[x, y] = rgb if mode == "RGB" else rgb + (128 if x % 2 else 255,)
    im.save(path)
    return path
