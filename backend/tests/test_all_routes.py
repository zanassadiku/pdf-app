"""Every route /api/formats advertises must actually convert a tiny real file (needs the full tool set)."""
import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

import app.converters  # noqa: F401
from app import pipeline, registry
from app.formats import FORMATS
from tests.helpers import make_image, needs


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def _build_fixtures(d: Path) -> dict[str, Path]:
    f: dict[str, Path] = {}
    f["txt"] = d / "in.txt"
    f["txt"].write_text("Hello world\n\nSecond paragraph.\n")
    f["md"] = d / "in.md"
    f["md"].write_text("# Title\n\n- one\n- two\n\nSome *text*.\n")
    f["html"] = d / "in.html"
    f["html"].write_text("<html><head><title>T</title></head><body><h1>Head</h1><p>Para</p></body></html>")
    f["csv"] = d / "in.csv"
    f["csv"].write_text("name,age\nAda,36\nBob,41\n")
    f["json"] = d / "in.json"
    f["json"].write_text(json.dumps([{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]))
    f["xml"] = d / "in.xml"
    f["xml"].write_text("<root><item>1</item><item>2</item></root>")
    f["svg"] = d / "in.svg"
    f["svg"].write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"><rect width="40" height="30" fill="red"/></svg>')
    base = make_image(d / "base.png")
    for fmt in ("png", "jpg", "webp", "tiff", "gif", "heic"):
        f[fmt] = d / f"in.{fmt}"
        if fmt == "png":
            f[fmt] = base
        else:
            pipeline.convert_file(base, "png", fmt, d / f"mk_{fmt}")
            f[fmt] = d / f"mk_{fmt}" / f"out.{fmt}"
    for fmt in ("docx", "odt", "pdf"):
        f[fmt] = pipeline.convert_file(f["txt"], "txt", fmt, d / f"mk_{fmt}").path
    f["epub"] = pipeline.convert_file(f["md"], "md", "epub", d / "mk_epub").path
    f["xlsx"] = pipeline.convert_file(f["csv"], "csv", "xlsx", d / "mk_xlsx").path
    f["ods"] = pipeline.convert_file(f["xlsx"], "xlsx", "ods", d / "mk_ods").path
    f["wav"] = d / "in.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-ar", "22050", str(f["wav"]))
    for fmt in ("mp3", "flac"):
        f[fmt] = pipeline.convert_file(f["wav"], "wav", fmt, d / f"mk_{fmt}").path
    f["mp4"] = d / "in.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10", "-f", "lavfi", "-i", "sine=duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(f["mp4"]))
    for fmt in ("mkv", "mov"):
        f[fmt] = pipeline.convert_file(f["mp4"], "mp4", fmt, d / f"mk_{fmt}").path
    return f


@needs("soffice")
@needs("pandoc")
@needs("ffmpeg")
@needs("pdftotext")
@needs("rsvg-convert")
def test_every_advertised_route_converts(tmp_path):
    fixtures = _build_fixtures(tmp_path)
    assert set(fixtures) == set(FORMATS), set(FORMATS) ^ set(fixtures)
    failures, count = [], 0
    for src in sorted(FORMATS):
        for dst in registry.targets_for(src):
            count += 1
            try:
                r = pipeline.convert_file(fixtures[src], src, dst, tmp_path / f"r_{src}_{dst}")
                if not r.path.exists() or r.path.stat().st_size == 0:
                    failures.append((src, dst, "empty output"))
            except Exception as exc:  # noqa: BLE001
                failures.append((src, dst, f"{type(exc).__name__}: {exc}"))
    assert count > 150
    assert not failures, "\n".join(map(str, failures))
