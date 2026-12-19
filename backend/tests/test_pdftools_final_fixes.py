"""Whole-branch review fixes for the PDF tools (I1-I7 and one-liners)."""
from pathlib import Path

import pikepdf
import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from app import tools
from app.errors import ConversionError
from app.pdftools import extras, optimize, spec
from app.pdftools import options as o
from tests.helpers import needs
from tests.pdf_helpers import make_pdf, page_count, page_markers


def run(tool_id, files, out_dir, **opts):
    tool = spec.get(tool_id)
    return tool.run(files, out_dir, o.validate(tool.options, opts), lambda p: None)


def _fake_gs(pages_out, log="", pdfa=False):
    """A stand-in for optimize.gs that writes a PDF with `pages_out` pages (and optional PDF/A marker)."""
    def fake(src, dst, extra=(), prefix_args=()):
        with pikepdf.open(src) as pdf:
            del pdf.pages[pages_out:]
            if pdfa:
                with pdf.open_metadata() as meta:
                    meta["pdfaid:part"] = "2"
                    meta["pdfaid:conformance"] = "B"
            pdf.save(dst)
        return log
    return fake


# ---------------- I1: Ghostscript output must keep every page ----------------

def test_compress_keeps_original_when_gs_loses_pages(tmp_path, monkeypatch):
    src = make_pdf(tmp_path / "in-0.pdf", 3)
    monkeypatch.setattr(optimize, "gs", _fake_gs(1))
    res = run("compress", [src], tmp_path)
    assert res.path.read_bytes() == src.read_bytes()
    assert res.meta["after"] == res.meta["before"]
    assert any("left as it is" in w for w in res.warnings)


def test_compress_warns_when_gs_reports_errors(tmp_path, monkeypatch):
    src = make_pdf(tmp_path / "in-0.pdf", 2)
    monkeypatch.setattr(optimize, "gs", _fake_gs(2, log="   **** Error reading a content stream.\n"))
    res = run("compress", [src], tmp_path)
    assert page_count(res.path) == 2
    assert any("check the result" in w for w in res.warnings)


def test_pdfa_rejects_output_with_missing_pages(tmp_path, monkeypatch):
    src = make_pdf(tmp_path / "in-0.pdf", 3)
    monkeypatch.setattr(optimize, "gs", _fake_gs(2, pdfa=True))
    with pytest.raises(ConversionError, match="^We couldn't convert this PDF to PDF/A.$"):
        run("pdf-to-pdfa", [src], tmp_path)


def test_pdfa_warns_when_gs_reports_errors(tmp_path, monkeypatch):
    src = make_pdf(tmp_path / "in-0.pdf", 2)
    monkeypatch.setattr(extras, "_icc_profile", lambda: "/nonexistent.icc")
    monkeypatch.setattr(optimize, "gs", _fake_gs(2, log="Output may be incorrect.\n", pdfa=True))
    res = run("pdf-to-pdfa", [src], tmp_path)
    assert any("check the result" in w for w in res.warnings)


# ---------------- I2: render the CropBox, as the pixel guard measures it ----------------

def _cropped_pdf(path: Path) -> Path:
    make_pdf(path, 2, size=(400, 400))
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        for page in pdf.pages:
            page.obj.CropBox = pikepdf.Array([0, 0, 200, 300])
        pdf.save(path)
    return path


def _spy_run(monkeypatch):
    seen: list[list[str]] = []
    real = tools.run

    def spy(cmd, *a, **kw):
        seen.append(list(cmd))
        return real(cmd, *a, **kw)
    monkeypatch.setattr(tools, "run", spy)
    return seen


@needs("pdftoppm")
def test_pdf_to_images_renders_the_cropbox(tmp_path, monkeypatch):
    seen = _spy_run(monkeypatch)
    res = run("pdf-to-images", [_cropped_pdf(tmp_path / "in-0.pdf")], tmp_path, dpi=72, pages="1")
    assert "-cropbox" in seen[-1]
    assert Image.open(res.path).size == (200, 300)


@needs("pdftoppm")
def test_thumbnails_render_the_cropbox(tmp_path, monkeypatch):
    seen = _spy_run(monkeypatch)
    run("thumbnails", [_cropped_pdf(tmp_path / "in-0.pdf")], tmp_path)
    assert "-cropbox" in seen[-1]
    assert Image.open(tmp_path / "p-0001.png").size == (260, 390)


# ---------------- I3: page tools keep document-level data ----------------

def _rich_pdf(path: Path, pages: int = 5) -> Path:
    """Pages with markers, an outline entry per page, a title, and a form field on every page."""
    c = canvas.Canvas(str(path), pagesize=(200, 300))
    for i in range(1, pages + 1):
        c.setFont("Helvetica", 18)
        c.drawString(20, 150, f"Page {i} marker")
        c.acroForm.textfield(name=f"field{i}", value=f"secret{i}", x=20, y=40, width=120, height=20)
        c.showPage()
    c.save()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_outline() as ol:
            for i in range(pages):
                ol.root.append(pikepdf.OutlineItem(f"Chapter {i + 1}", i))
        pdf.docinfo["/Title"] = "Report"
        pdf.save(path)
    return path


def _outline(path: Path) -> list[tuple[str, int | None]]:
    """(title, page index or None) for each top-level outline item."""
    with pikepdf.open(path) as pdf:
        ids = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        out = []
        with pdf.open_outline() as ol:
            for item in ol.root:
                dest = item.destination
                target = dest[0] if isinstance(dest, pikepdf.Array) and len(dest) else None
                out.append((item.title, ids.get(target.objgen) if target is not None else None))
        return out


def _fields(path: Path) -> list[str]:
    with pikepdf.open(path) as pdf:
        form = pdf.Root.get("/AcroForm")
        return sorted(str(f.T) for f in form.Fields) if form is not None else []


def _all_stream_bytes(path: Path) -> bytes:
    with pikepdf.open(path) as pdf:
        chunks = []
        for obj in pdf.objects:
            if isinstance(obj, pikepdf.Stream):
                try:
                    chunks.append(obj.read_bytes())
                except pikepdf.PdfError:
                    chunks.append(obj.read_raw_bytes())
            elif isinstance(obj, pikepdf.Dictionary) and "/V" in obj:
                chunks.append(bytes(obj.V) if isinstance(obj.V, pikepdf.String) else b"")
        return b"\n".join(chunks)


def test_remove_pages_keeps_outline_title_and_other_fields(tmp_path):
    src = _rich_pdf(tmp_path / "in-0.pdf")
    res = run("remove-pages", [src], tmp_path, pages="2")
    assert page_markers(res.path) == [1, 3, 4, 5]
    with pikepdf.open(res.path) as pdf:
        assert str(pdf.docinfo["/Title"]) == "Report"
    outline = dict(_outline(res.path))
    assert outline["Chapter 1"] == 0 and outline["Chapter 3"] == 1 and outline["Chapter 5"] == 3
    assert outline.get("Chapter 2") is None  # pointed at the removed page
    assert _fields(res.path) == ["field1", "field3", "field4", "field5"]


def test_removed_page_leaves_nothing_behind(tmp_path):
    src = _rich_pdf(tmp_path / "in-0.pdf")
    res = run("remove-pages", [src], tmp_path, pages="2")
    data = _all_stream_bytes(res.path)
    assert b"Page 2 marker" not in data and b"secret2" not in data
    assert b"Page 3 marker" in data


def test_extract_pages_keeps_outline_in_new_order(tmp_path):
    src = _rich_pdf(tmp_path / "in-0.pdf")
    res = run("extract-pages", [src], tmp_path, pages="4,1")
    assert page_markers(res.path) == [4, 1]
    outline = dict(_outline(res.path))
    assert outline["Chapter 4"] == 0 and outline["Chapter 1"] == 1
    assert b"Page 2 marker" not in _all_stream_bytes(res.path)


def test_organize_keeps_outline_and_rotates(tmp_path):
    src = _rich_pdf(tmp_path / "in-0.pdf", 4)
    res = run("organize", [src], tmp_path, order="3,1,4", rotations="1:90,4:-90")
    assert page_markers(res.path) == [3, 1, 4]
    with pikepdf.open(res.path) as pdf:
        assert [int(pg.get("/Rotate", 0)) % 360 for pg in pdf.pages] == [0, 90, 270]
        assert str(pdf.docinfo["/Title"]) == "Report"
    outline = dict(_outline(res.path))
    assert outline["Chapter 3"] == 0 and outline["Chapter 1"] == 1 and outline["Chapter 4"] == 2


def test_organize_reorder_only_keeps_every_page(tmp_path):
    src = _rich_pdf(tmp_path / "in-0.pdf", 3)
    res = run("organize", [src], tmp_path, order="3,2,1")
    assert page_markers(res.path) == [3, 2, 1]
    assert _fields(res.path) == ["field1", "field2", "field3"]


def test_merge_and_split_warn_about_outline_and_forms(tmp_path):
    rich = _rich_pdf(tmp_path / "rich.pdf", 2)
    plain = make_pdf(tmp_path / "plain.pdf", 2)
    assert any("Bookmarks" in w for w in run("merge", [plain, rich], tmp_path).warnings)
    assert not run("merge", [plain, plain], tmp_path).warnings
    assert any("Bookmarks" in w for w in run("split", [rich], tmp_path, mode="every", every=1).warnings)
    assert not run("split", [plain], tmp_path, mode="every", every=1).warnings


# ---------------- I4: every frame of a multi-frame image becomes a page ----------------

def _tiff(path: Path, frames: int = 3, mode="RGB") -> Path:
    colours = ["red", "green", "blue", "yellow", "white"]
    ims = [Image.new(mode, (60, 40), colours[i % len(colours)]) for i in range(frames)]
    ims[0].save(path, format="TIFF", save_all=True, append_images=ims[1:])
    return path


def test_images_to_pdf_expands_tiff_frames(tmp_path):
    res = run("images-to-pdf", [_tiff(tmp_path / "in-0.tiff"), _tiff(tmp_path / "in-1.tiff", 1)], tmp_path)
    assert page_count(res.path) == 4


def test_images_to_pdf_expands_frames_on_fixed_pages(tmp_path):
    res = run("images-to-pdf", [_tiff(tmp_path / "in-0.tiff")], tmp_path, page_size="a4")
    assert page_count(res.path) == 3


def test_images_to_pdf_animated_gif_uses_first_frame_with_warning(tmp_path):
    frames = [Image.new("RGB", (40, 40), c) for c in ("red", "green", "blue", "white")]
    gif = tmp_path / "in-0.gif"
    frames[0].save(gif, save_all=True, append_images=frames[1:])
    res = run("images-to-pdf", [gif], tmp_path)
    assert page_count(res.path) == 1
    assert any("first frame" in w for w in res.warnings)


def test_images_to_pdf_page_cap(tmp_path, monkeypatch):
    from app.pdftools import pdfio

    monkeypatch.setattr(pdfio, "MAX_PAGES", 4)
    a, b = _tiff(tmp_path / "in-0.tiff"), _tiff(tmp_path / "in-1.tiff")
    with pytest.raises(ConversionError, match="more than 4 pages"):
        run("images-to-pdf", [a, b], tmp_path)


def test_images_to_pdf_16bit_greyscale_is_scaled_not_clipped(tmp_path):
    p = tmp_path / "in-0.png"
    Image.new("I;16", (50, 30), 40000).save(p)  # 40000/65535 of full scale: mid grey, not white
    res = run("images-to-pdf", [p], tmp_path)
    with pikepdf.open(res.path) as pdf:
        xobj = next(iter(pdf.pages[0].Resources.XObject.values()))
        pixel = pikepdf.PdfImage(xobj).as_pil_image().convert("L").getpixel((10, 10))
    assert 140 <= pixel <= 170


def test_images_to_pdf_odd_mode_fails_friendly(tmp_path, monkeypatch):
    p = tmp_path / "in-0.png"
    Image.new("LA", (20, 20)).save(p)

    def boom(self, *a, **kw):
        raise ValueError("conversion not supported")
    monkeypatch.setattr(Image.Image, "convert", boom)
    with pytest.raises(ConversionError, match="^We couldn't read one of these images.$"):
        run("images-to-pdf", [p], tmp_path)


def test_ocr_multi_frame_tiff_becomes_a_multi_page_pdf(tmp_path, monkeypatch):
    seen: list[list[str]] = []

    def fake_run(cmd, *a, **kw):
        seen.append(list(cmd))
        Path(cmd[-1]).write_bytes(Path(cmd[-2]).read_bytes())
    monkeypatch.setattr(tools, "run", fake_run)
    res = run("ocr", [_tiff(tmp_path / "in-0.tiff")], tmp_path)
    assert page_count(res.path) == 3
    assert "--image-dpi" not in seen[0]


def test_ocr_multi_frame_tiff_page_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(optimize, "OCR_MAX_PAGES", 2)
    monkeypatch.setattr(tools, "run", lambda *a, **kw: pytest.fail("ocrmypdf must not run"))
    with pytest.raises(ConversionError, match="limited to 2 pages"):
        run("ocr", [_tiff(tmp_path / "in-0.tiff")], tmp_path)


def test_ocr_16bit_greyscale_image(tmp_path, monkeypatch):
    seen: list[list[str]] = []

    def fake_run(cmd, *a, **kw):
        seen.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(tools, "run", fake_run)
    p = tmp_path / "in-0.png"
    Image.new("I;16", (50, 30), 40000).save(p)
    run("ocr", [p], tmp_path)
    with Image.open(seen[0][-2]) as im:
        assert 140 <= im.convert("L").getpixel((10, 10)) <= 170


def test_ocr_odd_mode_fails_friendly(tmp_path, monkeypatch):
    p = tmp_path / "in-0.webp"
    Image.new("RGBA", (20, 20)).save(p)

    def boom(self, *a, **kw):
        raise ValueError("conversion not supported")
    monkeypatch.setattr(Image.Image, "convert", boom)
    with pytest.raises(ConversionError, match="^We couldn't read this image.$"):
        run("ocr", [p], tmp_path)


# ---------------- I5: long page selections are accepted ----------------

@pytest.mark.parametrize("tool_id,name", [
    ("remove-pages", "pages"), ("extract-pages", "pages"), ("organize", "order"), ("rotate", "pages"),
])
def test_long_page_spec_is_accepted(tool_id, name):
    text = ",".join(str(n) for n in range(1, 300, 2))  # every other page of a 300-page PDF
    assert len(text) > 300
    tool = spec.get(tool_id)
    assert o.validate(tool.options, {name: text})[name] == text
    assert next(x for x in tool.options if x.name == name).max_len == 4000


# ---------------- I7: repair always says the file was rebuilt ----------------

def test_repair_pikepdf_path_warns(tmp_path):
    src = make_pdf(tmp_path / "in-0.pdf", 2)
    res = run("repair", [src], tmp_path)
    assert res.warnings == ["The file was rebuilt; check that all pages are present."]
    assert spec.get("repair").note


# ---------------- one-liners ----------------

def test_compress_note_mentions_forms_and_tags():
    note = spec.get("compress").note
    assert "form" in note and "tag" in note
