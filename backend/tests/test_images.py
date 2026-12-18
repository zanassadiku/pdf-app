import zipfile  # noqa: F401

import pytest
from PIL import Image

import app.converters  # noqa: F401
from app import pipeline, registry
from tests.helpers import make_image, needs


def convert(src, src_fmt, dst_fmt, tmp_path, options=None):
    return pipeline.convert_file(src, src_fmt, dst_fmt, tmp_path / f"out_{dst_fmt}", options)


def pixels(path):
    with Image.open(path) as im:
        return list(im.convert("RGB").getdata())


def test_all_raster_pairs_registered():
    raster = ["png", "jpg", "webp", "tiff", "gif", "heic"]
    for s in raster:
        for d in raster:
            if s != d:
                assert registry.direct(s, d) is not None, (s, d)


def test_png_to_jpg_flattens_transparency_onto_white(tmp_path):
    src = tmp_path / "in.png"
    Image.new("RGBA", (4, 4), (255, 0, 0, 0)).save(src)  # fully transparent
    r = convert(src, "png", "jpg", tmp_path)
    with Image.open(r.path) as im:
        assert im.mode == "RGB"
        assert all(c >= 250 for c in im.getpixel((1, 1)))
    assert any("transparent" in w for w in r.warnings)


@pytest.mark.parametrize("fmt", ["tiff", "webp"])
def test_lossless_roundtrip_is_pixel_identical(tmp_path, fmt):
    src = make_image(tmp_path / "in.png")
    mid = convert(src, "png", fmt, tmp_path)
    back = pipeline.convert_file(mid.path, fmt, "png", tmp_path / "back")
    assert pixels(back.path) == pixels(src)


def test_exif_survives_jpg_to_png(tmp_path):
    exif = Image.Exif()
    exif[315] = "Tester"  # Artist
    src = tmp_path / "in.jpg"
    Image.new("RGB", (8, 8), (10, 20, 30)).save(src, exif=exif)
    r = convert(src, "jpg", "png", tmp_path)
    with Image.open(r.path) as im:
        assert im.getexif().get(315) == "Tester"


def test_animated_gif_warns_about_first_frame(tmp_path):
    src = tmp_path / "in.gif"
    frames = [Image.new("RGB", (8, 8), c) for c in [(255, 0, 0), (0, 255, 0)]]
    frames[0].save(src, save_all=True, append_images=frames[1:])
    r = convert(src, "gif", "png", tmp_path)
    assert any("first of 2 frames" in w for w in r.warnings)


def test_heic_roundtrip_is_visually_identical(tmp_path):
    pytest.importorskip("pillow_heif")
    src = make_image(tmp_path / "in.png")
    mid = convert(src, "png", "heic", tmp_path)
    back = pipeline.convert_file(mid.path, "heic", "png", tmp_path / "back")
    a, b = pixels(src), pixels(back.path)
    assert len(a) == len(b)
    diff = sum(abs(x - y) for p, q in zip(a, b) for x, y in zip(p, q)) / (len(a) * 3)
    assert diff < 3


def test_png_to_svg_embeds_picture(tmp_path):
    src = make_image(tmp_path / "in.png")
    r = convert(src, "png", "svg", tmp_path)
    text = r.path.read_text(encoding="utf-8")
    assert text.startswith("<svg") and "data:image/png;base64," in text and 'width="32"' in text
    assert any("embedded" in w for w in r.warnings)


def test_png_to_pdf_makes_a_pdf_and_flattens_alpha(tmp_path):
    src = make_image(tmp_path / "in.png", mode="RGBA")
    r = convert(src, "png", "pdf", tmp_path)
    assert r.path.read_bytes().startswith(b"%PDF")
    assert any("white" in w for w in r.warnings)


def test_jpg_to_pdf_does_not_reencode(tmp_path):
    src = tmp_path / "in.jpg"
    Image.new("RGB", (16, 16), (200, 50, 50)).save(src, quality=90)
    r = convert(src, "jpg", "pdf", tmp_path)
    assert src.read_bytes() in r.path.read_bytes()  # original JPEG stream embedded as-is


@needs("pdftoppm")
@needs("pdfinfo")
def test_pdf_to_png_page_option_and_bounds(tmp_path):
    src = make_image(tmp_path / "in.png")
    pdf = convert(src, "png", "pdf", tmp_path)
    r = pipeline.convert_file(pdf.path, "pdf", "png", tmp_path / "pg", {"dpi": 96})
    with Image.open(r.path) as im:
        assert abs(im.width - 32) <= 2 and abs(im.height - 24) <= 2
    with pytest.raises(Exception, match="does not exist"):
        pipeline.convert_file(pdf.path, "pdf", "png", tmp_path / "pg2", {"page": 5})


@needs("rsvg-convert")
def test_svg_to_png_and_pdf(tmp_path):
    src = tmp_path / "in.svg"
    src.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="10">'
        '<rect width="20" height="10" fill="red"/></svg>'
    )
    png = convert(src, "svg", "png", tmp_path, {"scale": 2})
    with Image.open(png.path) as im:
        assert im.size == (40, 20)
    pdf = convert(src, "svg", "pdf", tmp_path)
    assert pdf.path.read_bytes().startswith(b"%PDF")


@needs("rsvg-convert")
def test_svg_cannot_read_other_local_files(tmp_path):
    secret = tmp_path / "secret.png"
    make_image(secret)
    src = tmp_path / "evil.svg"
    src.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="32" height="24"><image width="32" height="24" xlink:href="file:///{secret.as_posix().lstrip("/")}"/></svg>'
    )
    (tmp_path / "isolated").mkdir()
    isolated = tmp_path / "isolated" / "evil.svg"
    isolated.write_bytes(src.read_bytes())
    r = pipeline.convert_file(isolated, "svg", "png", tmp_path / "o")
    # librsvg refuses files outside the SVG's own directory: the picture must stay blank.
    with Image.open(r.path) as im:
        assert im.convert("RGBA").getextrema()[3] == (0, 0)


# ---- hardening / error branches ----

import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402

from app import errors  # noqa: E402
from app.converters import images  # noqa: E402


def raises(src, src_fmt, dst_fmt, tmp_path, options=None, match=""):
    with pytest.raises(errors.ConversionError, match=match) as ei:
        convert(src, src_fmt, dst_fmt, tmp_path, options)
    assert str(tmp_path) not in str(ei.value)
    return ei.value


def test_corrupt_image_gives_friendly_error(tmp_path):
    src = tmp_path / "in.png"
    src.write_bytes(b"this is not a png")
    raises(src, "png", "jpg", tmp_path, match="could not be read as an image")


def test_corrupt_image_to_svg_and_pdf_give_friendly_error(tmp_path):
    src = tmp_path / "in.png"
    src.write_bytes(b"nope")
    raises(src, "png", "svg", tmp_path, match="could not be read")
    raises(src, "png", "pdf", tmp_path, match="could not be read")


def test_truncated_image_does_not_leak_raw_exception(tmp_path):
    good = make_image(tmp_path / "good.png")
    src = tmp_path / "cut.png"
    src.write_bytes(good.read_bytes()[:60])
    raises(src, "png", "jpg", tmp_path, match="image")


def test_oversized_input_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "MAX_IMAGE_BYTES", 10)
    src = make_image(tmp_path / "in.png")
    raises(src, "png", "jpg", tmp_path, match="too large")


def test_missing_input_is_friendly(tmp_path):
    raises(tmp_path / "absent.png", "png", "jpg", tmp_path, match="could not be converted")


def test_too_many_pixels_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "MAX_PIXELS", 100)
    src = make_image(tmp_path / "in.png")  # 32x24 = 768 px
    raises(src, "png", "jpg", tmp_path, match="too many pixels")
    raises(src, "png", "pdf", tmp_path, match="too many pixels")
    raises(src, "png", "svg", tmp_path, match="too many pixels")


def test_decompression_bomb_pillow_error_is_friendly(tmp_path, monkeypatch):
    src = make_image(tmp_path / "in.png")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)  # Pillow raises above 2x the limit
    raises(src, "png", "jpg", tmp_path, match="too many pixels")


def test_decompression_bomb_warning_is_friendly(tmp_path, monkeypatch):
    src = make_image(tmp_path / "in.png")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 600)  # between 1x and 2x: Pillow only warns
    raises(src, "png", "jpg", tmp_path, match="too many pixels")


def test_many_frames_are_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "MAX_FRAMES_COUNTED", 2)
    src = tmp_path / "in.gif"
    frames = [Image.new("RGB", (8, 8), (i * 40, 0, 0)) for i in range(6)]
    frames[0].save(src, save_all=True, append_images=frames[1:])
    r = convert(src, "gif", "png", tmp_path)
    assert any("more than 2 frames" in w for w in r.warnings)


@pytest.mark.parametrize("bad", ["abc", "0", "101", "-3"])
def test_bad_quality_option_rejected(tmp_path, bad):
    src = make_image(tmp_path / "in.png")
    raises(src, "png", "jpg", tmp_path, {"quality": bad}, match="quality")


def test_quality_option_is_applied(tmp_path):
    src = make_image(tmp_path / "in.png", size=(64, 64))
    low = convert(src, "png", "jpg", tmp_path, {"quality": 5}).path.stat().st_size
    high = convert(src, "png", "jpg", tmp_path / "h", {"quality": 95}).path.stat().st_size
    assert low < high


def test_lossy_webp_option(tmp_path):
    src = make_image(tmp_path / "in.png")
    r = convert(src, "png", "webp", tmp_path, {"lossless": False, "quality": 50})
    with Image.open(r.path) as im:
        assert im.format == "WEBP"


def test_palette_png_to_heic_and_tiff_work(tmp_path):
    pytest.importorskip("pillow_heif")
    src = tmp_path / "p.png"
    Image.new("P", (8, 8)).save(src)
    for fmt in ("heic", "tiff", "gif"):
        r = convert(src, "png", fmt, tmp_path)
        assert r.path.exists()


def test_png_to_pdf_with_corrupt_pdf_builder_is_friendly(tmp_path, monkeypatch):
    import img2pdf

    def boom(*a, **k):
        raise Exception("secret " + str(tmp_path))

    monkeypatch.setattr(img2pdf, "convert", boom)
    src = make_image(tmp_path / "in.png")
    raises(src, "png", "pdf", tmp_path, match="Could not build a PDF")


def test_svg_embed_is_valid_base64_for_odd_sizes(tmp_path):
    import base64
    import re

    src = tmp_path / "in.png"
    Image.new("RGB", (50, 50), (1, 2, 3)).save(src)
    text = convert(src, "png", "svg", tmp_path).path.read_text(encoding="utf-8")
    payload = re.search(r"base64,([^\"]+)", text).group(1)
    assert base64.b64decode(payload, validate=True) == src.read_bytes()


# --- SVG / PDF paths with the tools faked so the error branches run everywhere ---


def fake_run(monkeypatch, handler):
    monkeypatch.setattr(images, "run", handler)


def test_svg_scale_validation(tmp_path):
    src = tmp_path / "in.svg"
    src.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
    raises(src, "svg", "png", tmp_path, {"scale": "x"}, match="scale must be a number")
    raises(src, "svg", "png", tmp_path, {"scale": 0}, match="between 0 and 8")
    raises(src, "svg", "png", tmp_path, {"scale": 9}, match="between 0 and 8")
    raises(src, "svg", "png", tmp_path, {"scale": "nan"}, match="between 0 and 8")


def test_svg_huge_output_rejected_before_rendering(tmp_path, monkeypatch):
    fake_run(monkeypatch, lambda *a, **k: pytest.fail("must not render"))
    src = tmp_path / "in.svg"
    src.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100000" height="100000"/>')
    raises(src, "svg", "png", tmp_path, {"scale": 1}, match="too many pixels")
    vb = tmp_path / "vb.svg"
    vb.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100000 100000"/>')
    raises(vb, "svg", "png", tmp_path / "x", {"scale": 1}, match="too many pixels")


def test_svg_render_runs_isolated_with_safe_flags(tmp_path, monkeypatch):
    seen = {}

    def handler(cmd, timeout=None):
        seen["cmd"] = cmd
        seen["siblings"] = sorted(p.name for p in Path(cmd[-1]).parent.iterdir())
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    fake_run(monkeypatch, handler)
    src = tmp_path / "in.svg"
    src.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
    (tmp_path / "other.png").write_bytes(b"secret")
    convert(src, "svg", "png", tmp_path)
    assert seen["cmd"][0] == "rsvg-convert" and "-u" not in seen["cmd"] and "--unlimited" not in seen["cmd"]
    assert seen["siblings"] == ["input.svg"]
    assert not Path(seen["cmd"][-1]).parent.exists()  # private dir cleaned up


def test_svg_renderer_without_output_is_friendly(tmp_path, monkeypatch):
    fake_run(monkeypatch, lambda cmd, timeout=None: subprocess.CompletedProcess(cmd, 0, "", ""))
    src = tmp_path / "in.svg"
    src.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
    raises(src, "svg", "pdf", tmp_path, match="could not be converted")


def test_svg_oversized_input_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "MAX_IMAGE_BYTES", 5)
    src = tmp_path / "in.svg"
    src.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    raises(src, "svg", "pdf", tmp_path, match="too large")


PDFINFO = "Pages:           {pages}\nPage size:      {w} x {h} pts (A4)\n"


def pdf_fake(monkeypatch, pages=3, w=612, h=792, write=True, calls=None):
    def handler(cmd, timeout=None):
        if calls is not None:
            calls.append(cmd)
        if cmd[0] == "pdfinfo":
            return subprocess.CompletedProcess(cmd, 0, PDFINFO.format(pages=pages, w=w, h=h), "")
        if write:
            Path(cmd[-1] + ".png").write_bytes(b"png")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    fake_run(monkeypatch, handler)


def test_pdf_to_png_page_out_of_range(tmp_path, monkeypatch):
    pdf_fake(monkeypatch)
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    raises(src, "pdf", "png", tmp_path, {"page": 5}, match="does not exist")
    raises(src, "pdf", "png", tmp_path, {"page": 0}, match="page must be between")
    raises(src, "pdf", "png", tmp_path, {"page": "x"}, match="page must be a whole number")


def test_pdf_to_png_dpi_capped_and_warns_for_other_pages(tmp_path, monkeypatch):
    calls = []
    pdf_fake(monkeypatch, calls=calls)
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    r = convert(src, "pdf", "png", tmp_path, {"dpi": 5000, "page": 2})
    cmd = calls[-1]
    assert cmd[cmd.index("-r") + 1] == "600"
    assert any("page 2 of 3" in w for w in r.warnings)


def test_pdf_to_png_huge_page_rejected(tmp_path, monkeypatch):
    pdf_fake(monkeypatch, w=14400, h=14400)
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    raises(src, "pdf", "png", tmp_path, {"dpi": 600}, match="too many pixels")


def test_pdf_to_png_missing_output_is_friendly(tmp_path, monkeypatch):
    pdf_fake(monkeypatch, write=False)
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    raises(src, "pdf", "png", tmp_path, match="could not be converted")


def test_pdf_to_png_oversized_input_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "MAX_IMAGE_BYTES", 2)
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    raises(src, "pdf", "png", tmp_path, match="too large")
