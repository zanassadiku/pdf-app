import pytest
from PIL import Image, ImageDraw, ImageFont

from app.errors import ConversionError
from app.pdftools import options as o
from app.pdftools import spec
from tests.helpers import needs
from tests.pdf_helpers import make_pdf, page_count, page_markers, text_of


def run(tool_id, files, out_dir, **opts):
    tool = spec.get(tool_id)
    return tool.run(files, out_dir, o.validate(tool.options, opts), lambda p: None)


def photo_pdf(path, pages=2):
    import img2pdf

    imgs = []
    for i in range(pages):
        im = Image.effect_noise((900, 1200), 80).convert("RGB")
        p = path.parent / f"n{i}.png"
        im.save(p)
        imgs.append(str(p))
    path.write_bytes(img2pdf.convert(imgs))
    return path


def hello_image(path, fmt_mode="RGB"):
    im = Image.new("RGB", (1200, 400), "white")
    ImageDraw.Draw(im).text((60, 120), "HELLO WORLD", fill="black", font=ImageFont.load_default(size=120))
    if fmt_mode == "RGBA":
        im = im.convert("RGBA")
    im.save(path)
    return path


@needs("gs")
def test_compress_reduces_size(tmp_path):
    src = photo_pdf(tmp_path / "big.pdf")
    res = run("compress", [src], tmp_path, level="extreme")
    assert res.meta["after"] < res.meta["before"] and page_count(res.path) == 2


@needs("gs")
def test_compress_never_grows(tmp_path):
    src = make_pdf(tmp_path / "t.pdf", 1)
    res = run("compress", [src], tmp_path, level="low")
    assert res.path.stat().st_size <= src.stat().st_size
    assert page_markers(res.path) == [1]
    assert res.meta["after"] <= res.meta["before"]


@needs("gs")
def test_compress_already_small_keeps_original(tmp_path):
    src = make_pdf(tmp_path / "t.pdf", 1)
    res = run("compress", [src], tmp_path, level="extreme")
    if res.meta["after"] == res.meta["before"]:
        assert res.path.read_bytes() == src.read_bytes()
        assert any("already well compressed" in w for w in res.warnings)


def test_gs_helper_accepts_prefix_args():
    import inspect

    from app.pdftools import optimize

    assert "prefix_args" in inspect.signature(optimize.gs).parameters


@needs("gs")
def test_repair_truncated_xref(tmp_path):
    src = make_pdf(tmp_path / "t.pdf", 3)
    data = src.read_bytes()
    broken = tmp_path / "b.pdf"
    broken.write_bytes(data[: data.rfind(b"startxref")] + b"startxref\n999999\n%%EOF\n")
    res = run("repair", [broken], tmp_path)
    assert page_markers(res.path) == [1, 2, 3]


def test_repair_garbage_fails_friendly(tmp_path):
    bad = tmp_path / "g.pdf"
    bad.write_bytes(b"%PDF-1.4\ntotal garbage")
    with pytest.raises(ConversionError, match="repair"):
        run("repair", [bad], tmp_path)


@needs("ocrmypdf")
@needs("tesseract")
def test_ocr_image_to_searchable_pdf(tmp_path):
    img = hello_image(tmp_path / "scan.png")
    res = run("ocr", [img], tmp_path)
    assert "HELLO" in text_of(res.path).upper()


@needs("ocrmypdf")
@needs("tesseract")
def test_ocr_webp_rgba_is_normalised(tmp_path):
    img = tmp_path / "in-0.webp"
    hello_image(img, "RGBA")
    res = run("ocr", [img], tmp_path)
    assert "HELLO" in text_of(res.path).upper()


@needs("ocrmypdf")
def test_ocr_page_cap(tmp_path, monkeypatch):
    from app.pdftools import optimize

    monkeypatch.setattr(optimize, "OCR_MAX_PAGES", 2)
    with pytest.raises(ConversionError, match="limited"):
        run("ocr", [make_pdf(tmp_path / "t.pdf", 3)], tmp_path)
