import io
import zipfile

import pikepdf
import pytest
from PIL import Image

from app.errors import ConversionError
from app.pdftools import options as o
from app.pdftools import spec
from tests.helpers import needs
from tests.pdf_helpers import make_pdf, page_count, page_markers, text_of


def run(tool_id, files, out_dir, **opts):
    tool = spec.get(tool_id)
    return tool.run(files, out_dir, o.validate(tool.options, opts), lambda p: None)


def img(path, color, size=(120, 80), mode="RGB", fmt="PNG"):
    Image.new(mode, size, color).save(path, format=fmt)
    return path


def test_images_to_pdf_order_and_sizes(tmp_path):
    a = img(tmp_path / "in-0.png", "red", (120, 80))
    b = img(tmp_path / "in-1.jpg", "blue", (60, 90), fmt="JPEG")
    res = run("images-to-pdf", [a, b], tmp_path)
    assert page_count(res.path) == 2
    with pikepdf.open(res.path) as p:
        w0, h0 = (float(v) for v in list(p.pages[0].mediabox)[2:])
        w1, h1 = (float(v) for v in list(p.pages[1].mediabox)[2:])
    assert w0 > h0 and h1 > w1  # "fit" keeps each image's own shape


@pytest.mark.parametrize("fmt,ext", [("PNG", "png"), ("JPEG", "jpg")])
def test_images_to_pdf_one_pixel_image(tmp_path, fmt, ext):
    a = img(tmp_path / f"in-0.{ext}", "white", (1, 1), fmt=fmt)
    res = run("images-to-pdf", [a], tmp_path)
    assert page_count(res.path) == 1


def test_images_to_pdf_a4_and_alpha(tmp_path):
    a = img(tmp_path / "in-0.png", (255, 0, 0, 0), mode="RGBA")
    res = run("images-to-pdf", [a], tmp_path, page_size="a4", margin=10)
    assert res.warnings and "transparency" in res.warnings[0]
    with pikepdf.open(res.path) as p:
        w, h = (float(v) for v in list(p.pages[0].mediabox)[2:])
    assert round(w) in (595, 842) and round(h) in (595, 842)


def test_images_to_pdf_jpeg_is_embedded_losslessly(tmp_path):
    j = img(tmp_path / "in-0.jpg", "green", (64, 64), fmt="JPEG")
    res = run("images-to-pdf", [j], tmp_path)
    with pikepdf.open(res.path) as p:
        xobj = next(iter(p.pages[0].Resources.XObject.values()))
        assert xobj.Filter == "/DCTDecode" and xobj.read_raw_bytes() == j.read_bytes()


@needs("pdftoppm")
def test_pdf_to_images_zip_and_single(tmp_path):
    src = make_pdf(tmp_path / "in-0.pdf", 3)
    res = run("pdf-to-images", [src], tmp_path, dpi=72)
    assert res.path.suffix == ".zip"
    with zipfile.ZipFile(res.path) as z:
        assert z.namelist() == ["page-0001.png", "page-0002.png", "page-0003.png"]
        Image.open(io.BytesIO(z.read("page-0002.png"))).verify()
    one = run("pdf-to-images", [src], tmp_path, dpi=72, pages="2", format="jpg")
    assert one.path.suffix == ".jpg" and Image.open(one.path).size == (200, 300)


@needs("pdftoppm")
def test_pdf_to_images_pixel_cap(tmp_path):
    big = make_pdf(tmp_path / "in-0.pdf", 1, size=(14400, 14400))
    with pytest.raises(ConversionError, match="DPI"):
        run("pdf-to-images", [big], tmp_path, dpi=300)


@needs("soffice")
def test_html_to_pdf(tmp_path):
    h = tmp_path / "in-0.html"
    h.write_text("<html><body><h1>Hello PDF world</h1><p>Some text</p></body></html>", encoding="utf-8")
    res = run("html-to-pdf", [h], tmp_path)
    assert "Hello PDF world" in text_of(res.path)


@needs("gs")
def test_pdf_to_pdfa(tmp_path):
    src = make_pdf(tmp_path / "in-0.pdf", 2)
    res = run("pdf-to-pdfa", [src], tmp_path)
    assert page_markers(res.path) == [1, 2]
    with pikepdf.open(res.path) as p:
        meta = p.open_metadata()
        assert meta.get("pdfaid:part") == "2"
    assert res.warnings


def _box(path, i=0):
    with pikepdf.open(path) as p:
        return tuple(float(v) for v in list(p.pages[i].mediabox)[2:])


def test_images_to_pdf_orientation(tmp_path):
    wide = img(tmp_path / "in-0.png", "red", (120, 80))
    tall = img(tmp_path / "in-1.png", "red", (80, 120))
    w, h = _box(run("images-to-pdf", [wide], tmp_path, page_size="a4").path)
    assert w > h
    w, h = _box(run("images-to-pdf", [tall], tmp_path, page_size="a4").path)
    assert h > w
    w, h = _box(run("images-to-pdf", [wide], tmp_path, page_size="letter", orientation="portrait").path)
    assert h > w
    w, h = _box(run("images-to-pdf", [tall], tmp_path, page_size="letter", orientation="landscape").path)
    assert w > h


@needs("gs")
def test_pdf_to_pdfa_missing_marker_is_an_error(tmp_path, monkeypatch):
    from app.pdftools import optimize

    monkeypatch.setattr(optimize, "gs", lambda src, dst, extra=(), prefix_args=(): dst.write_bytes(src.read_bytes()) or "")
    src = make_pdf(tmp_path / "in-0.pdf", 1)
    with pytest.raises(ConversionError, match="PDF/A"):
        run("pdf-to-pdfa", [src], tmp_path)
