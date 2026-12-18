import re
from pathlib import Path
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


# --- review round 1 ---

def test_input_exactly_at_cap_proceeds(tmp_path, monkeypatch):
    monkeypatch.setattr(doc_mod, "MAX_DOC_BYTES", 5)
    monkeypatch.setattr(doc_mod, "run", lambda cmd, *a, **k: Path(cmd[cmd.index("-o") + 1]).write_text("ok"))
    src = tmp_path / "in.md"
    src.write_bytes(b"12345")
    assert registry.direct("md", "html")(src, tmp_path / "o.html", {}) == []
    src.write_bytes(b"123456")
    with pytest.raises(ConversionError, match="too large"):
        registry.direct("md", "html")(src, tmp_path / "o2.html", {})


_EMPTY_AST = '{"pandoc-api-version":[1,23],"meta":{},"blocks":[]}'


def _fake_pandoc(seen=None):
    """Stand-in for tools.run: writes valid JSON for the AST stage, plain text otherwise."""
    def fake(cmd, *a, **k):
        if seen is not None:
            seen.append(cmd)
        Path(cmd[cmd.index("-o") + 1]).write_text(_EMPTY_AST if cmd[cmd.index("-t") + 1] == "json" else "x")
    return fake


@pytest.mark.parametrize("dst_fmt,name", [("md", "markdown"), ("html", "html"), ("docx", "docx"),
                                         ("odt", "odt"), ("epub", "epub"), ("txt", "plain")])
def test_pandoc_format_names(tmp_path, monkeypatch, dst_fmt, name):
    seen = []
    monkeypatch.setattr(doc_mod, "run", _fake_pandoc(seen))
    src_fmt = "epub" if dst_fmt != "epub" else "md"
    src = tmp_path / "in.bin"
    src.write_bytes(b"x")
    registry.direct(src_fmt, dst_fmt)(src, tmp_path / "out.bin", {})
    cmd = seen[0]
    assert cmd[0] == "pandoc" and "--sandbox" in cmd and cmd[-1] == str(src)
    assert cmd[cmd.index("-f") + 1] == doc_mod._PANDOC_NAMES[src_fmt]
    if dst_fmt in doc_mod._BINARY_TARGETS:
        # stage 1 (sandboxed) parses to JSON; stage 2 (unsandboxed) only ever reads the sanitised AST
        assert cmd[cmd.index("-t") + 1] == "json"
        w = seen[1]
        assert "--sandbox" not in w and w[w.index("-f") + 1] == "json" and w[w.index("-t") + 1] == name
        assert w[-1] != str(src) and w[w.index("-o") + 1] == str(tmp_path / "out.bin")
    else:
        assert cmd[cmd.index("-t") + 1] == name
        assert cmd[cmd.index("-o") + 1] == str(tmp_path / "out.bin")


def test_pandoc_source_names(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(doc_mod, "run", lambda cmd, *a, **k: (seen.append(cmd), Path(cmd[cmd.index("-o") + 1]).write_text("x")))
    src = tmp_path / "in.bin"
    src.write_bytes(b"x")
    for s, name in [("md", "markdown"), ("html", "html"), ("docx", "docx"), ("odt", "odt"), ("epub", "epub")]:
        registry.direct(s, "txt")(src, tmp_path / "o.txt", {})
        assert seen[-1][seen[-1].index("-f") + 1] == name


def test_pdf_with_no_text_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(doc_mod, "run", lambda cmd, *a, **k: Path(cmd[-1]).write_text(" \n\f\n"))
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    w = registry.direct("pdf", "txt")(src, tmp_path / "o.txt", {})
    assert w == ["No text found; the PDF may be scanned."]


def test_pdf_with_text_does_not_warn(tmp_path, monkeypatch):
    monkeypatch.setattr(doc_mod, "run", lambda cmd, *a, **k: Path(cmd[-1]).write_text("hello"))
    src = tmp_path / "in.pdf"
    src.write_bytes(b"%PDF")
    assert registry.direct("pdf", "txt")(src, tmp_path / "o.txt", {}) == []


@pytest.mark.parametrize("has_image", [True, False])
@pytest.mark.parametrize("dst_fmt", ["docx", "odt", "epub"])
def test_image_drop_warning_follows_the_ast(tmp_path, monkeypatch, has_image, dst_fmt):
    img = '{"t":"Image","c":[["",[],[]],[{"t":"Str","c":"alt"}],["a.png",""]]}'
    ast = '{"pandoc-api-version":[1,23],"meta":{},"blocks":[{"t":"Para","c":[%s]}]}' % (img if has_image else "")

    def fake(cmd, *a, **k):
        Path(cmd[cmd.index("-o") + 1]).write_text(ast if cmd[cmd.index("-t") + 1] == "json" else "x")

    monkeypatch.setattr(doc_mod, "run", fake)
    src = tmp_path / "in.txt"
    src.write_text("whatever", encoding="utf-8")
    w = registry.direct("md", dst_fmt)(src, tmp_path / "o.bin", {})
    assert (doc_mod.IMAGES_DROPPED in w) is has_image


def test_no_image_warning_for_html_target(tmp_path, monkeypatch):
    monkeypatch.setattr(doc_mod, "run", lambda cmd, *a, **k: Path(cmd[cmd.index("-o") + 1]).write_text("x"))
    src = tmp_path / "in.md"
    src.write_text("![a](b.png)")
    assert registry.direct("md", "html")(src, tmp_path / "o.html", {}) == []


def _png(path, n=64):
    import struct, zlib

    raw = b"".join(b"\x00" + bytes((255, 0, 0)) * n for _ in range(n))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _images_in_pdf(pdf):
    import subprocess

    out = subprocess.run(["pdfimages", "-list", str(pdf)], capture_output=True, text=True, check=True).stdout
    return max(0, len(out.strip().splitlines()) - 2)


def _fodt(path, image_xml):
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><office:document '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" office:version="1.2" '
        'office:mimetype="application/vnd.oasis.opendocument.text"><office:body><office:text><text:p>Hi'
        '<draw:frame draw:name="i" text:anchor-type="as-char" svg:width="5cm" svg:height="5cm">'
        f"{image_xml}</draw:frame></text:p></office:text></office:body></office:document>",
        encoding="utf-8",
    )


@needs("soffice")
@needs("pdfimages")
def test_embedded_image_still_renders_but_linked_one_does_not(tmp_path):
    """Control + leak check with a real PNG: an embedded image must appear in the PDF; the same image
    reached through an external file:/// link (ODF) must not (BlockUntrustedRefererLinks)."""
    import base64

    secret = tmp_path / "secret.png"
    _png(secret)
    embedded = tmp_path / "embedded.fodt"
    _fodt(embedded, f"<draw:image><office:binary-data>{base64.b64encode(secret.read_bytes()).decode()}"
                    "</office:binary-data></draw:image>")
    linked = tmp_path / "linked.fodt"
    _fodt(linked, f'<draw:image xlink:href="{secret.as_uri()}" xlink:type="simple" '
                  'xlink:show="embed" xlink:actuate="onLoad"/>')
    from app.tools import soffice_convert

    e_pdf, l_pdf = tmp_path / "e.pdf", tmp_path / "l.pdf"
    soffice_convert(embedded, e_pdf)
    soffice_convert(linked, l_pdf)
    assert _images_in_pdf(e_pdf) == 1  # control: the check can see images
    assert _images_in_pdf(l_pdf) == 0, "externally linked image leaked into the output"


@needs("soffice")
@needs("pdfimages")
def test_docx_external_image_link_is_not_fetched(tmp_path):
    secret = tmp_path / "secret.png"
    _png(secret)
    docx = tmp_path / "linked.docx"
    rels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    drels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             f'<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{secret.as_uri()}" TargetMode="External"/></Relationships>')
    body = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:body><w:p><w:r><w:t>Hi</w:t></w:r>'
            '<w:r><w:drawing><wp:inline><wp:extent cx="100000" cy="100000"/><wp:docPr id="1" name="p"/>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
            '<pic:nvPicPr><pic:cNvPr id="1" name="p"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:link="rId9"/></pic:blipFill><pic:spPr/></pic:pic></a:graphicData></a:graphic>'
            '</wp:inline></w:drawing></w:r></w:p></w:body></w:document>')
    ct = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", body)
        z.writestr("word/_rels/document.xml.rels", drels)
    r = pipeline.convert_file(docx, "docx", "pdf", tmp_path / "out")
    assert _images_in_pdf(r.path) == 0, "externally linked image leaked into the output"


# --- binary-target (docx/odt/epub) two-stage pandoc: untrusted input must not leak local files ---

def _zip_names_and_bytes(path):
    with zipfile.ZipFile(path) as z:
        return z.namelist(), b"".join(z.read(n) for n in z.namelist())


@needs("pandoc")
@pytest.mark.parametrize("dst_fmt", ["docx", "odt", "epub"])
def test_pandoc_binary_targets_do_not_embed_local_images_or_meta_files(tmp_path, dst_fmt):
    secret = tmp_path / "secret.png"
    _png(secret)
    css = tmp_path / "leak.css"
    css.write_text("/* CSS-LEAK-MARKER */")
    md = (f"---\ntitle: T\ncover-image: {secret}\nstylesheet: {css}\n---\n\n# Head\n\n"
          f"![alt text](file://{secret})\n\n![rel](secret.png)\n")
    src = tmp_path / "in.md"
    src.write_text(md, encoding="utf-8")
    r = pipeline.convert_file(src, "md", dst_fmt, tmp_path / "out")
    names, blob = _zip_names_and_bytes(r.path)
    # (odt always carries Thumbnails/thumbnail.png; that is pandoc's own, not the secret)
    assert not any(n.lower().endswith((".png", ".jpg")) and not n.startswith("Thumbnails/") for n in names), names
    assert secret.read_bytes() not in blob
    assert b"CSS-LEAK-MARKER" not in blob
    assert doc_mod.IMAGES_DROPPED in r.warnings and doc_mod.RAW_DROPPED not in r.warnings
    assert not list(tmp_path.glob("out*.ast.json")) and not list((tmp_path / "out").glob("*.ast.json"))


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


@needs("pandoc")
def test_stage2_ast_has_no_images_or_raw_nodes_anywhere(tmp_path, monkeypatch):
    import json

    seen = []
    real_run = doc_mod.run

    def spy(cmd, *a, **k):
        if "json" == cmd[cmd.index("-f") + 1]:
            seen.append(json.loads(Path(cmd[-1]).read_text(encoding="utf-8")))
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(doc_mod, "run", spy)
    src = tmp_path / "in.md"
    src.write_text('---\ntitle: "![t](t.png)"\nauthor: "![a](a.png)"\ndate: "![d](d.png)"\n'
                   'cover-image: c.png\n---\n\n![b](b.png) <img src="x.png">\n\n<video src="v.mp4"></video>\n',
                   encoding="utf-8")
    for fmt in ("docx", "odt", "epub"):
        pipeline.convert_file(src, "md", fmt, tmp_path / f"o_{fmt}")
    assert len(seen) == 3
    for ast in seen:
        types = {n.get("t") for n in _walk(ast)}
        assert not types & {"Image", "RawBlock", "RawInline"}, types
        assert set(ast["meta"]) <= {"title", "author", "date", "lang"}


@needs("pandoc")
@pytest.mark.parametrize("dst_fmt", ["docx", "odt", "epub"])
@pytest.mark.parametrize("field", ["title", "author", "date"])
@pytest.mark.parametrize("relative", [False, True])
def test_image_in_metadata_is_not_embedded(tmp_path, monkeypatch, dst_fmt, field, relative):
    secret = tmp_path / "secret.png"
    _png(secret)
    monkeypatch.chdir(tmp_path)
    ref = "secret.png" if relative else secret.as_uri()
    meta = f'title: "![x]({ref})"\n' if field == "title" else f'title: T\n{field}: "![x]({ref})"\n'
    src = tmp_path / "in.md"
    src.write_text(f"---\n{meta}---\n\nbody\n", encoding="utf-8")
    r = pipeline.convert_file(src, "md", dst_fmt, tmp_path / "out")
    _names, blob = _zip_names_and_bytes(r.path)
    assert secret.read_bytes() not in blob


@needs("pandoc")
@pytest.mark.parametrize("raw", ['<img src="secret.png">', '<img src="{uri}">', '<video src="secret.png"></video>'])
@pytest.mark.parametrize("dst_fmt", ["docx", "odt", "epub"])
def test_raw_html_media_is_not_embedded(tmp_path, monkeypatch, raw, dst_fmt):
    secret = tmp_path / "secret.png"
    _png(secret)
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "in.md"
    src.write_text("hello\n\n" + raw.replace("{uri}", secret.as_uri()) + "\n\ntail\n", encoding="utf-8")
    r = pipeline.convert_file(src, "md", dst_fmt, tmp_path / "out")
    _names, blob = _zip_names_and_bytes(r.path)
    assert secret.read_bytes() not in blob


# --- I7: data: URI images survive, everything else still does not ---

def _png_bytes(tmp_path):
    p = tmp_path / "pix.png"
    _png(p)
    return p.read_bytes()


@needs("pandoc")
@pytest.mark.parametrize("dst_fmt", ["docx", "odt", "epub"])
def test_data_uri_image_survives_but_file_refs_do_not(tmp_path, monkeypatch, dst_fmt):
    import base64

    png = _png_bytes(tmp_path)
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"\x89PNG\r\n\x1a\nSECRETFILE" + b"\0" * 50)
    monkeypatch.chdir(tmp_path)
    b64 = base64.b64encode(png).decode()
    src = tmp_path / "in.md"
    src.write_text(f"![embedded](data:image/png;base64,{b64})\n\n![f](file://{secret})\n\n![r](secret.png)\n",
                   encoding="utf-8")
    r = pipeline.convert_file(src, "md", dst_fmt, tmp_path / "out")
    names, blob = _zip_names_and_bytes(r.path)
    assert png in blob  # the data: image was kept (pandoc decoded it, no file/network access)
    assert b"SECRETFILE" not in blob
    assert doc_mod.IMAGES_DROPPED in r.warnings  # the two file refs were dropped


@needs("pandoc")
@pytest.mark.parametrize("url", ["data:/etc/passwd", "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
                                 "DATA:image/png;base64,AAAA", "data:image/png;base64,AA AA",
                                 "data:image/png;base64,AAAA#../../secret.png", "data:text/plain,hello"])
def test_malformed_or_unsafe_data_uris_are_dropped(tmp_path, monkeypatch, url):
    import json

    monkeypatch.chdir(tmp_path)
    seen = []
    real_run = doc_mod.run

    def spy(cmd, *a, **k):
        if cmd[cmd.index("-f") + 1] == "json":
            seen.append(json.loads(Path(cmd[-1]).read_text(encoding="utf-8")))
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(doc_mod, "run", spy)
    src = tmp_path / "in.md"
    src.write_text(f"![x]({url})\n", encoding="utf-8")
    pipeline.convert_file(src, "md", "docx", tmp_path / "out")
    assert not any(n.get("t") == "Image" for n in _walk(seen[0]))


@needs("pandoc")
def test_dropped_raw_markup_is_warned(tmp_path):
    src = tmp_path / "in.md"
    src.write_text('hello\n\n<video src="x.mp4"></video>\n', encoding="utf-8")
    r = pipeline.convert_file(src, "md", "docx", tmp_path / "out")
    assert doc_mod.RAW_DROPPED in r.warnings


def test_pandoc_gets_a_heap_cap(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(doc_mod, "run", _fake_pandoc(seen))
    src = tmp_path / "in.md"
    src.write_text("x")
    for dst in ("html", "docx"):
        registry.direct("md", dst)(src, tmp_path / f"o.{dst}", {})
    assert all("+RTS" in c and "-M1024m" in c for c in seen)
