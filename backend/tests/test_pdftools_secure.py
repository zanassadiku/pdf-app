import re

import pikepdf
import pytest

from app.errors import ConversionError
from app.pdftools import options as o
from app.pdftools import spec
from tests.helpers import needs
from tests.pdf_helpers import make_pdf, page_count, page_markers, text_of


def run(tool_id, files, out_dir, **opts):
    tool = spec.get(tool_id)
    return tool.run(files, out_dir, o.validate(tool.options, opts), lambda p: None)


@needs("pdftotext")
def test_page_numbers_formats_and_start(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 3)
    txt = text_of(run("page-numbers", [src], tmp_path, format="n-of-total", start=5).path)
    for n in (5, 6, 7):  # pdftotext may collapse the spaces around "/"
        assert re.search(rf"{n}\s*/\s*3", txt)
    assert page_markers(run("page-numbers", [src], tmp_path).path) == [1, 2, 3]  # original text intact


@needs("pdftotext")
def test_page_numbers_subset(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 3)
    txt = text_of(run("page-numbers", [src], tmp_path, format="page-n", pages="2").path)
    assert "Page 2" in txt.replace("marker", "") and txt.count("Page 1 marker") == 1


def test_page_numbers_warns_on_rotated(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 2)
    with pikepdf.open(src, allow_overwriting_input=True) as p:
        p.pages[0].rotate(90, relative=True)
        p.save(src)
    assert run("page-numbers", [src], tmp_path).warnings


@needs("pdftotext")
def test_watermark_text_and_layers(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 2)
    for layer in ("over", "under"):
        res = run("watermark", [src], tmp_path, text="CONFIDENTIAL", layer=layer, angle="0")
        assert "CONFIDENTIAL" in text_of(res.path) and page_markers(res.path) == [1, 2]
    with pytest.raises(o.OptionError):
        o.validate(spec.get("watermark").options, {})


def test_watermark_handles_non_latin(tmp_path):
    res = run("watermark", [make_pdf(tmp_path / "s.pdf", 1)], tmp_path, text="Čeština ✓ Привет")
    assert page_count(res.path) == 1


def test_crop_mm_and_percent(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 1, size=(200, 300))
    with pikepdf.open(run("crop", [src], tmp_path, unit="mm", top=10, left=10).path) as p:
        x0, y0, x1, y1 = [float(v) for v in p.pages[0].cropbox]
    assert round(x0) == 28 and round(y1) == 272 and (x1, y0) == (200, 0)
    with pikepdf.open(run("crop", [src], tmp_path, unit="percent", right=10, bottom=10).path) as p:
        x0, y0, x1, y1 = [float(v) for v in p.pages[0].cropbox]
    assert (round(x1), round(y0)) == (180, 30)


def test_crop_everything_fails(tmp_path):
    with pytest.raises(ConversionError, match="whole page"):
        run("crop", [make_pdf(tmp_path / "s.pdf", 1)], tmp_path, unit="percent", top=60, bottom=40)


def test_protect_then_unlock_roundtrip(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 2)
    prot = run("protect", [src], tmp_path, password="s3cret").path
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(prot)
    with pikepdf.open(prot, password="s3cret") as p:
        assert p.is_encrypted and p.encryption.R == 6 and len(p.pages) == 2
    unlocked = run("unlock", [prot], tmp_path, password="s3cret").path
    with pikepdf.open(unlocked) as p:
        assert not p.is_encrypted
    assert page_markers(unlocked) == [1, 2]


def test_unlock_errors(tmp_path):
    prot = run("protect", [make_pdf(tmp_path / "s.pdf", 1)], tmp_path, password="pw").path
    with pytest.raises(ConversionError, match="not correct"):
        run("unlock", [prot], tmp_path, password="nope")
    with pytest.raises(ConversionError, match="needs its password"):
        run("unlock", [prot], tmp_path)
    res = run("unlock", [make_pdf(tmp_path / "plain.pdf", 1)], tmp_path)
    assert res.warnings


def test_protect_rejects_already_encrypted(tmp_path):
    prot = run("protect", [make_pdf(tmp_path / "s.pdf", 1)], tmp_path, password="pw").path
    with pytest.raises(ConversionError, match="password"):
        run("protect", [prot], tmp_path, password="x")


def test_crop_respects_existing_cropbox(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 1, size=(200, 300))
    with pikepdf.open(src, allow_overwriting_input=True) as p:
        p.pages[0].cropbox = [50, 50, 150, 250]
        p.save(src)
    with pikepdf.open(run("crop", [src], tmp_path, unit="mm", top=10, left=10).path) as p:
        x0, y0, x1, y1 = [float(v) for v in p.pages[0].cropbox]
    assert x0 >= 50 and y0 >= 50 and x1 <= 150 and y1 <= 250
    assert round(x0) == 78 and round(y1) == 222


def test_password_never_in_errors_or_warnings(tmp_path):
    prot = run("protect", [make_pdf(tmp_path / "s.pdf", 1)], tmp_path, password="hunter2hunter2").path
    with pytest.raises(ConversionError) as info:
        run("unlock", [prot], tmp_path, password="wrongpw-9999")
    exc = info.value
    for text in (str(exc), str(exc.__cause__), str(exc.__context__)):
        assert "wrongpw-9999" not in text and "hunter2hunter2" not in text
    res = run("unlock", [prot], tmp_path, password="hunter2hunter2")
    assert all("hunter2hunter2" not in w for w in res.warnings)
