import re
import zipfile

import pytest

import app.converters  # noqa: F401
from app import pipeline, registry
from app.converters import documents as doc_mod
from app.errors import ConversionError
from tests.helpers import needs


def run(tmp_path, name, text, src_fmt, dst_fmt):
    src = tmp_path / name
    src.write_text(text, encoding="utf-8")
    return pipeline.convert_file(src, src_fmt, dst_fmt, tmp_path / f"out_{dst_fmt}")


def test_expected_routes_are_registered():
    for pair in [("md", "html"), ("docx", "md"), ("html", "epub"), ("docx", "odt"), ("txt", "pdf"),
                 ("pdf", "txt"), ("pdf", "docx"), ("epub", "txt")]:
        assert registry.direct(*pair) is not None, pair
    assert registry.direct("txt", "md") is None  # reached by chaining, not directly
    assert registry.find_path("md", "pdf") == ["md", "docx", "pdf"]


@needs("pandoc")
def test_md_to_html(tmp_path):
    r = run(tmp_path, "in.md", "# Hello\n\nworld *there*\n", "md", "html")
    html = r.path.read_text(encoding="utf-8")
    assert "<h1" in html and "<em>there</em>" in html


@needs("pandoc")
def test_md_docx_md_roundtrip_keeps_heading_and_list(tmp_path):
    r = run(tmp_path, "in.md", "# Title\n\n- one\n- two\n", "md", "docx")
    back = pipeline.convert_file(r.path, "docx", "md", tmp_path / "back")
    text = back.path.read_text(encoding="utf-8")
    assert "Title" in text and "one" in text and "two" in text


@needs("soffice")
def test_txt_to_docx_and_odt_via_libreoffice(tmp_path):
    for fmt in ("docx", "odt"):
        r = run(tmp_path, "in.txt", "Hello *literal* stars\n", "txt", fmt)
        assert zipfile.is_zipfile(r.path)


@needs("soffice")
@needs("pdftotext")
def test_txt_to_pdf_and_back_to_text(tmp_path):
    pdf = run(tmp_path, "in.txt", "Hello PDF world\n", "txt", "pdf")
    assert pdf.path.read_bytes().startswith(b"%PDF")
    back = pipeline.convert_file(pdf.path, "pdf", "txt", tmp_path / "back")
    assert "Hello PDF world" in back.path.read_text(encoding="utf-8")


@needs("soffice")
def test_pdf_to_docx_keeps_text(tmp_path):
    pdf = run(tmp_path, "in.txt", "Hello editable world\n", "txt", "pdf")
    docx = pipeline.convert_file(pdf.path, "pdf", "docx", tmp_path / "docx")
    xml = zipfile.ZipFile(docx.path).read("word/document.xml").decode("utf-8")
    assert "Hello" in re.sub(r"<[^>]+>", "", xml)
    assert any("approximate" in w for w in docx.warnings)


# --- error branches (no external tools required) ---

ALL_FNS = [
    ("md", "html"), ("docx", "md"), ("epub", "txt"),  # pandoc
    ("docx", "pdf"), ("txt", "docx"),  # libreoffice
    ("pdf", "docx"), ("pdf", "txt"),
]


@pytest.mark.parametrize("pair", ALL_FNS)
def test_oversized_input_is_rejected_before_running_tools(tmp_path, monkeypatch, pair):
    monkeypatch.setattr(doc_mod, "MAX_DOC_BYTES", 3)
    called = []
    monkeypatch.setattr(doc_mod, "run", lambda *a, **k: called.append(a))
    monkeypatch.setattr(doc_mod, "soffice_convert", lambda *a, **k: called.append(a))
    src = tmp_path / "in.bin"
    src.write_bytes(b"12345678")
    with pytest.raises(ConversionError, match="too large") as ei:
        registry.direct(*pair)(src, tmp_path / "out.bin", {})
    assert not called
    assert str(tmp_path) not in str(ei.value)


@pytest.mark.parametrize("pair", [("md", "html"), ("pdf", "txt")])
def test_missing_output_is_friendly_and_logged(tmp_path, monkeypatch, caplog, pair):
    monkeypatch.setattr(doc_mod, "run", lambda *a, **k: None)  # tool "succeeds" but writes nothing
    src = tmp_path / "in.bin"
    src.write_bytes(b"x")
    with caplog.at_level("WARNING", logger=doc_mod.log.name):
        with pytest.raises(ConversionError) as ei:
            registry.direct(*pair)(src, tmp_path / "out.bin", {})
    assert str(ei.value) == "The document could not be converted."
    assert "no output" in caplog.text


def test_missing_input_is_friendly(tmp_path):
    with pytest.raises(ConversionError) as ei:
        registry.direct("md", "html")(tmp_path / "gone.md", tmp_path / "o.html", {})
    assert str(tmp_path) not in str(ei.value)


def test_pandoc_command_is_sandboxed_and_shell_free(tmp_path, monkeypatch):
    seen = []

    def fake_run(cmd, *a, **k):
        seen.append(cmd)
        (tmp_path / "o.html").write_text("x")

    monkeypatch.setattr(doc_mod, "run", fake_run)
    src = tmp_path / "in.md"
    src.write_text("x")
    registry.direct("md", "html")(src, tmp_path / "o.html", {})
    assert isinstance(seen[0], list) and "--sandbox" in seen[0] and "--standalone" in seen[0]


@needs("pdftotext")
def test_garbage_pdf_gives_friendly_error(tmp_path):
    src = tmp_path / "bad.pdf"
    src.write_bytes(b"this is not a pdf")
    with pytest.raises(ConversionError) as ei:
        pipeline.convert_file(src, "pdf", "txt", tmp_path / "o")
    assert str(tmp_path) not in str(ei.value)
