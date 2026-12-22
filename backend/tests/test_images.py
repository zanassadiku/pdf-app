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
    mid = convert(src, "png", fmt, tmp_path, {"lossless": True} if fmt == "webp" else None)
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


PDFINFO = "Pages:           {pages}\n{sizes}"


def pdf_fake(monkeypatch, pages=3, w=612, h=792, write=True, calls=None, sizes=None):
    """`sizes` maps page number -> (w, h); other pages use w/h. Only the requested page is listed."""
    sizes = sizes or {}

    def handler(cmd, timeout=None):
        if calls is not None:
            calls.append(cmd)
        if cmd[0] == "pdfinfo":
            if "-f" not in cmd:
                return subprocess.CompletedProcess(cmd, 0, f"Pages:           {pages}\n", "")
            n = int(cmd[cmd.index("-f") + 1])
            if n > pages:  # real poppler: "Wrong page range given" and a non-zero exit
                raise errors.ConversionError("pdfinfo failed to convert this file.")
            pw, ph = sizes.get(n, (w, h))
            return subprocess.CompletedProcess(cmd, 0, f"Pages:           {pages}\nPage {n:>4} size:      {pw} x {ph} pts\n", "")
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


def test_pdf_to_png_checks_the_requested_page_size(tmp_path, monkeypatch):
    pdf_fake(monkeypatch, sizes={3: (14400, 14400)})
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    assert convert(src, "pdf", "png", tmp_path, {"page": 1}).path.exists()
    raises(src, "pdf", "png", tmp_path / "x", {"page": 3, "dpi": 600}, match="too many pixels")


def test_pdf_to_png_without_page_size_is_refused(tmp_path, monkeypatch):
    fake_run(monkeypatch, lambda cmd, timeout=None: subprocess.CompletedProcess(cmd, 0, "Pages: 1\n", ""))
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    raises(src, "pdf", "png", tmp_path, match="could not be converted")


# --- SVG size parsing ---

SVG_NS = 'xmlns="http://www.w3.org/2000/svg"'


@pytest.mark.parametrize("root", [
    f'<svg {SVG_NS} stroke-width="1" width="100000" height="100000">',   # prefixed/other attrs ignored
    f'<svg {SVG_NS} width="1000in" height="1000in">',
    f'<svg {SVG_NS} width="100000mm" height="100000mm">',
    f'<svg {SVG_NS} width="100%" height="100%" viewBox="0 0 100000 100000">',
    f'<svg {SVG_NS} data-x="a>b" width="100000" height="100000">',       # '>' inside an attribute
    f'<svg {SVG_NS} width="100000" viewBox="0 0 10 10">',                # aspect ratio from viewBox
])
def test_svg_size_check_cannot_be_bypassed(tmp_path, monkeypatch, root):
    fake_run(monkeypatch, lambda *a, **k: pytest.fail("must not render"))
    src = tmp_path / "in.svg"
    src.write_text(root + "</svg>")
    raises(src, "svg", "png", tmp_path, {"scale": 1}, match="too many pixels")


def test_svg_size_check_with_long_comment_before_root(tmp_path, monkeypatch):
    fake_run(monkeypatch, lambda *a, **k: pytest.fail("must not render"))
    src = tmp_path / "in.svg"
    src.write_text("<!--" + "x" * 200_000 + f'--><svg {SVG_NS} width="100000" height="100000"></svg>')
    raises(src, "svg", "png", tmp_path, {"scale": 1}, match="too many pixels")


@pytest.mark.parametrize("text", [
    f'<svg {SVG_NS}></svg>',                                         # no size at all
    f'<svg {SVG_NS} width="50%" height="50%"></svg>',                # percentages and no viewBox
    f'<svg {SVG_NS} width="abc" height="10"></svg>',
    "<svg><<<",                                                      # malformed
    "<html/>",                                                       # wrong root
    "",                                                              # empty
    '<!DOCTYPE svg [<!ENTITY a "aaaa">]><svg width="1" height="1">&a;</svg>',  # entities refused
])
def test_svg_with_unreadable_size_is_refused(tmp_path, monkeypatch, text):
    fake_run(monkeypatch, lambda *a, **k: pytest.fail("must not render"))
    src = tmp_path / "in.svg"
    src.write_text(text)
    raises(src, "svg", "png", tmp_path, match="no readable size")


def test_svg_reasonable_sizes_render(tmp_path, monkeypatch):
    def handler(cmd, timeout=None):
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    fake_run(monkeypatch, handler)
    for i, root in enumerate([f'<svg {SVG_NS} width="2in" height="1in">', f'<svg {SVG_NS} viewBox="0 0 10 10">',
                              f'<svg {SVG_NS} height="5cm" viewBox="0 0 2 1">']):
        src = tmp_path / f"{i}.svg"
        src.write_text(root + "</svg>")
        assert convert(src, "svg", "png", tmp_path / str(i)).path.exists()


# --- bit depth ---


def i16(path, values):
    im = Image.new("I;16", (len(values), 1))
    for x, v in enumerate(values):
        im.putpixel((x, 0), v)
    im.save(path)
    return path


@pytest.mark.parametrize("fmt", ["png", "tiff"])
def test_16_bit_is_kept_for_png_and_tiff(tmp_path, fmt):
    src = i16(tmp_path / "in.png", [0, 300, 40000, 65535])
    r = convert(src, "png", fmt, tmp_path) if fmt != "png" else None
    if fmt == "png":
        src_tiff = tmp_path / "in.tiff"
        Image.open(src).save(src_tiff)
        r = convert(src_tiff, "tiff", "png", tmp_path)
    with Image.open(r.path) as im:
        assert im.mode.startswith("I;16")
        assert [im.getpixel((x, 0)) for x in range(4)] == [0, 300, 40000, 65535]
    assert not any("Bit depth" in w for w in r.warnings)


def test_16_bit_png_to_png_roundtrip_via_tiff_values_preserved(tmp_path):
    src = i16(tmp_path / "a.png", [1, 2, 60000])
    mid = convert(src, "png", "tiff", tmp_path)
    back = pipeline.convert_file(mid.path, "tiff", "png", tmp_path / "back")
    with Image.open(back.path) as im:
        assert [im.getpixel((x, 0)) for x in range(3)] == [1, 2, 60000]


@pytest.mark.parametrize("dst", ["jpg", "webp", "gif"])
def test_16_bit_to_8_bit_targets_scales_and_warns(tmp_path, dst):
    src = i16(tmp_path / "in.png", [0, 32768, 65535])
    r = convert(src, "png", dst, tmp_path, {"lossless": True} if dst == "webp" else None)
    assert "Bit depth reduced to 8-bit." in r.warnings
    with Image.open(r.path) as im:
        vals = [im.convert("L").getpixel((x, 0)) for x in range(3)]
    assert vals[0] < 10 and 100 < vals[1] < 156 and vals[2] > 245


def test_16_bit_to_pdf_warns(tmp_path):
    src = tmp_path / "in.png"
    Image.new("I;16", (40, 40), 65535).save(src)
    r = convert(src, "png", "pdf", tmp_path)
    assert "Bit depth reduced to 8-bit." in r.warnings and r.path.read_bytes().startswith(b"%PDF")


def test_float_image_to_tiff_kept_and_to_png_scaled(tmp_path):
    src = tmp_path / "f.tiff"
    f = Image.new("F", (2, 1))
    f.putpixel((0, 0), -5.0)
    f.putpixel((1, 0), 10.0)
    f.save(src)
    r = convert(src, "tiff", "jpg", tmp_path)
    assert "Bit depth reduced to 8-bit." in r.warnings
    with Image.open(r.path) as im:
        assert im.convert("L").getpixel((0, 0)) < 10 and im.convert("L").getpixel((1, 0)) > 245


# --- frames, booleans, cleanup, logging ---


def test_frame_cap_default_is_small():
    assert images.MAX_FRAMES_COUNTED <= 50


def test_frame_cap_stops_seeking(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "MAX_FRAMES_COUNTED", 3)
    src = tmp_path / "in.gif"
    frames = [Image.new("RGB", (8, 8), (i * 20, 0, 0)) for i in range(10)]
    frames[0].save(src, save_all=True, append_images=frames[1:])
    from PIL import GifImagePlugin

    seen = []
    orig = GifImagePlugin.GifImageFile.seek
    monkeypatch.setattr(GifImagePlugin.GifImageFile, "seek", lambda self, n: (seen.append(n), orig(self, n))[1])
    r = convert(src, "gif", "png", tmp_path)
    assert max(seen) <= 4
    assert any("more than 3 frames" in w for w in r.warnings)


def test_multi_frame_gif_to_pdf_warns(tmp_path):
    src = tmp_path / "in.gif"
    frames = [Image.new("RGB", (8, 8), c) for c in [(255, 0, 0), (0, 255, 0)]]
    frames[0].save(src, save_all=True, append_images=frames[1:])
    r = convert(src, "gif", "pdf", tmp_path)
    assert any("first frame" in w for w in r.warnings)


@pytest.mark.parametrize("value,expected", [("false", False), ("0", False), ("no", False), (False, False),
                                             ("true", True), ("1", True), (True, True)])
def test_boolean_option_parsing(value, expected):
    assert images._bool_option({"x": value}, "x", not expected) is expected
    assert images._bool_option({}, "x", expected) is expected


def test_boolean_option_rejects_garbage(tmp_path):
    with pytest.raises(errors.ConversionError, match="lossless must be true or false"):
        images._bool_option({"lossless": "maybe"}, "lossless", True)
    src = make_image(tmp_path / "in.png")
    raises(src, "png", "webp", tmp_path, {"lossless": "maybe"}, match="lossless")


def test_lossless_false_string_gives_lossy_webp(tmp_path):
    import random

    rnd = random.Random(1)
    src = tmp_path / "in.png"
    noise = Image.new("RGB", (64, 64))
    noise.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(64 * 64)])
    noise.save(src)
    lossless = convert(src, "png", "webp", tmp_path / "a", {"lossless": True}).path.stat().st_size
    lossy = convert(src, "png", "webp", tmp_path / "b", {"lossless": "false", "quality": 20}).path.stat().st_size
    assert lossy < lossless


def test_norm_png_removed_when_pdf_build_fails(tmp_path, monkeypatch):
    import img2pdf

    monkeypatch.setattr(img2pdf, "convert", lambda *a, **k: (_ for _ in ()).throw(Exception("x")))
    src = make_image(tmp_path / "in.png")
    out = tmp_path / "out_pdf"
    raises(src, "png", "pdf", tmp_path, match="PDF")
    assert not list(out.rglob("*_norm.png")) and not list(tmp_path.rglob("*_norm.png"))


def test_norm_png_removed_when_normalising_fails(tmp_path, monkeypatch):
    src = make_image(tmp_path / "in.png")
    monkeypatch.setattr(images, "_flatten", lambda im: (_ for _ in ()).throw(RuntimeError("boom")))
    raises(src, "png", "pdf", tmp_path, match="could not be converted")
    assert not list(tmp_path.rglob("*_norm.png"))


def test_failures_are_logged_at_warning_level(tmp_path, caplog):
    src = tmp_path / "in.png"
    src.write_bytes(b"garbage")
    with caplog.at_level("WARNING", logger="app.converters.images"):
        raises(src, "png", "jpg", tmp_path, match="could not be read")
    assert any(r.levelname == "WARNING" and "could not open image" in r.getMessage() for r in caplog.records)


def test_unexpected_exception_is_logged_and_hidden(tmp_path, monkeypatch, caplog):
    src = make_image(tmp_path / "in.png")
    monkeypatch.setattr(images, "_flatten", lambda im: (_ for _ in ()).throw(RuntimeError("secret /srv/x")))
    with caplog.at_level("WARNING", logger="app.converters.images"):
        err = raises(src, "png", "jpg", tmp_path, match="could not be converted")
    assert "secret" not in str(err)
    assert any("secret /srv/x" in r.getMessage() and r.levelname == "WARNING" for r in caplog.records)


def test_pdf_out_of_range_page_gets_friendly_error_before_sized_pdfinfo(tmp_path, monkeypatch):
    calls = []
    pdf_fake(monkeypatch, pages=2, calls=calls)
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    raises(src, "pdf", "png", tmp_path, {"page": 5}, match=r"Page 5 does not exist \(the document has 2 pages\)")
    assert all("-f" not in c for c in calls)  # the ranged pdfinfo (which would fail) was never run
    assert convert(src, "pdf", "png", tmp_path / "ok", {"page": 2}).path.exists()


@pytest.mark.parametrize("root", [
    f'<svg {SVG_NS} width="10em" height="10em">',
    f'<svg {SVG_NS} width="10ex" height="10">',
    f'<svg {SVG_NS} font-size="9999" width="10em" height="1">',
    f'<svg {SVG_NS} font-size="9999" width="10" height="10">',
    f'<svg {SVG_NS} style="font-size:9999px" width="10" height="10">',
    f'<svg {SVG_NS} width="5000%" height="100%" viewBox="0 0 10 10">',
    f'<svg {SVG_NS} width="100%" height="101%" viewBox="0 0 10 10">',
])
def test_svg_em_ex_style_and_big_percent_refused(tmp_path, monkeypatch, root):
    fake_run(monkeypatch, lambda *a, **k: pytest.fail("must not render"))
    src = tmp_path / "in.svg"
    src.write_text(root + "</svg>")
    raises(src, "svg", "png", tmp_path, match="no readable size")


def test_svg_percent_up_to_100_falls_back_to_viewbox(tmp_path, monkeypatch):
    def handler(cmd, timeout=None):
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    fake_run(monkeypatch, handler)
    src = tmp_path / "in.svg"
    src.write_text(f'<svg {SVG_NS} width="100%" height="50%" viewBox="0 0 10 10"></svg>')
    assert convert(src, "svg", "png", tmp_path).path.exists()


@pytest.mark.parametrize("mode", ["I;16B", "I;16L"])
def test_other_16_bit_byte_orders_are_kept_for_png(tmp_path, mode):
    im = Image.new(mode, (4, 4), 300)
    src = tmp_path / "in.tiff"
    im.save(src)
    r = pipeline.convert_file(src, "tiff", "png", tmp_path / "o")
    with Image.open(r.path) as out:
        assert out.mode.startswith("I;16") and out.getpixel((0, 0)) == 300
    assert not any("Bit depth" in w for w in r.warnings)


def test_normalising_byte_order_direct():
    from app.converters.images import _to_8bit

    assert _to_8bit(Image.new("I;16B", (1, 1), 65280)).getpixel((0, 0)) == 255


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_float_image_does_not_crash(tmp_path, value):
    f = Image.new("F", (4, 4), value)
    src = tmp_path / "f.tiff"
    f.save(src)
    r = convert(src, "tiff", "jpg", tmp_path)
    assert "Bit depth reduced to 8-bit." in r.warnings
    with Image.open(r.path) as im:
        assert im.size == (4, 4)


# ---- size defaults: smallest file that still looks the same --------------------------------------

def _photo_like(path, size=256):
    """Smooth gradients plus fine detail, so lossy and lossless encoders behave like on a photo."""
    import random

    rnd = random.Random(7)
    im = Image.new("RGB", (size, size))
    im.putdata([((x * 255) // size, (y * 255) // size, (x + y + rnd.randrange(24)) % 256)
                for y in range(size) for x in range(size)])
    im.save(path)
    return path


def test_webp_and_heic_default_to_small_lossy_files(tmp_path):
    src = _photo_like(tmp_path / "in.png")
    small = convert(src, "png", "webp", tmp_path / "a").path.stat().st_size
    exact = convert(src, "png", "webp", tmp_path / "b", {"lossless": True}).path.stat().st_size
    assert small < exact / 2


def test_heic_default_is_smaller_than_lossless(tmp_path):
    pytest.importorskip("pillow_heif")
    src = _photo_like(tmp_path / "in.png")
    small = convert(src, "png", "heic", tmp_path / "a").path.stat().st_size
    exact = convert(src, "png", "heic", tmp_path / "b", {"lossless": True}).path.stat().st_size
    assert small < exact


def test_jpg_default_is_quality_90_progressive_full_colour(tmp_path):
    src = _photo_like(tmp_path / "in.png")
    out = convert(src, "png", "jpg", tmp_path / "a").path
    q95 = convert(src, "png", "jpg", tmp_path / "b", {"quality": 95}).path
    assert out.stat().st_size < q95.stat().st_size
    with Image.open(out) as im:
        assert im.info.get("progressive") or im.info.get("progression")
        from PIL import JpegImagePlugin

        assert JpegImagePlugin.get_sampling(im) == 0  # 4:4:4, colour edges stay sharp


def test_tiff_uses_lossless_deflate(tmp_path):
    src = _photo_like(tmp_path / "in.png")
    out = convert(src, "png", "tiff", tmp_path).path
    with Image.open(out) as im:
        assert im.info.get("compression") == "tiff_adobe_deflate"
    assert pixels(out) == pixels(src)
