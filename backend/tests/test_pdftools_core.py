import pytest

from app.errors import ConversionError
from app.pdftools import options, pages, pdfio, spec
from tests.pdf_helpers import make_pdf, page_count


# ---- pages ----
def test_parse_forms():
    assert pages.parse("1-3, 5 ,8-") == [(1, 3), (5, 5), (8, None)]
    assert pages.parse("-4") == [(1, 4)]


@pytest.mark.parametrize("bad", ["", "0", "a", "3-1", "1,,2", "1-2-3", "-", "1;2"])
def test_parse_rejects(bad):
    with pytest.raises(pages.PageSpecError):
        pages.parse(bad)


def test_resolve_order_and_dedupe():
    assert pages.resolve("3,1-2,2", 5) == [2, 0, 1]
    assert pages.resolve("3,1,3", 5, dedupe=False) == [2, 0, 2]
    assert pages.resolve("4-", 6) == [3, 4, 5]


def test_resolve_out_of_range():
    with pytest.raises(ConversionError, match="10 pages"):
        pages.resolve("12", 10)


def test_resolve_groups():
    assert pages.resolve_groups("1-2,5,7-", 8) == [[0, 1], [4], [6, 7]]


# ---- options ----
OPTS = (
    spec.Opt("n", "N", "int", default=2, min=1, max=10),
    spec.Opt("mode", "Mode", "select", default="a", choices=("a", "b")),
    spec.Opt("pw", "Password", "password", required=True),
    spec.Opt("pg", "Pages", "pages", default=""),
    spec.Opt("on", "On", "bool", default=False),
    spec.Opt("t", "Text", "text", default="", max_len=5),
    spec.Opt("f", "F", "float", default=1.5, min=0, max=3),
)


def test_validate_defaults_and_coercion():
    out = options.validate(OPTS, {"pw": "x", "n": "7", "on": "true", "f": "2.5"})
    assert out == {"n": 7, "mode": "a", "pw": "x", "pg": "", "on": True, "t": "", "f": 2.5}


@pytest.mark.parametrize(
    "raw",
    [{}, {"pw": "x", "zzz": 1}, {"pw": "x", "n": 11}, {"pw": "x", "n": True}, {"pw": "x", "mode": "c"},
     {"pw": "x", "pg": "3-1"}, {"pw": "x", "t": "toolong"}, {"pw": "x", "t": "a\nb"}, {"pw": "x", "f": 9}, "nope"],
)
def test_validate_rejects(raw):
    with pytest.raises(options.OptionError):
        options.validate(OPTS, raw)


# ---- registry ----
def _dummy(files, out_dir, opts, progress):  # pragma: no cover
    raise AssertionError


def test_register_and_public():
    tool = spec.ToolSpec("zz-test", "organize", "T", "b", ("pdf",), 1, 1, "pdf", _dummy, options=OPTS[:2])
    spec.register(tool)
    try:
        assert spec.get("zz-test") is tool
        pub = tool.public()
        assert pub["id"] == "zz-test" and pub["options"][0]["name"] == "n" and "run" not in pub
        with pytest.raises(ValueError):
            spec.register(tool)
    finally:
        spec.TOOLS.pop("zz-test")


def test_accepts_format():
    assert spec.accepts_format(("pdf",), "pdf") and not spec.accepts_format(("pdf",), "png")
    assert spec.accepts_format(("image",), "heic") and not spec.accepts_format(("image",), "svg")
    assert spec.accepts_format(("pdf", "image"), "jpg") and spec.accepts_format(("html",), "html")


# ---- pdfio ----
def test_open_pdf_friendly_errors(tmp_path):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(ConversionError, match="not a valid PDF"):
        pdfio.open_pdf(bad)
    import pikepdf

    good = make_pdf(tmp_path / "g.pdf", 2)
    enc = tmp_path / "e.pdf"
    with pikepdf.open(good) as p:
        p.save(enc, encryption=pikepdf.Encryption(user="pw", owner="pw", R=6))
    with pytest.raises(ConversionError, match="password protected"):
        pdfio.open_pdf(enc)
    with pytest.raises(ConversionError, match="not correct"):
        pdfio.open_pdf(enc, "wrong")
    with pdfio.open_pdf(enc, "pw") as p:
        assert len(p.pages) == 2
    assert page_count(good) == 2


def test_make_zip(tmp_path):
    a, b = tmp_path / "a.bin", tmp_path / "b.bin"
    a.write_bytes(b"1")
    b.write_bytes(b"2")
    out = pdfio.make_zip([(a, "one.pdf"), (b, "two.pdf")], tmp_path / "o.zip")
    import zipfile

    with zipfile.ZipFile(out) as z:
        assert z.namelist() == ["one.pdf", "two.pdf"] and z.read("two.pdf") == b"2"


# ---- review fixes ----
@pytest.mark.parametrize(
    "raw",
    [{"n": float("nan")}, {"n": float("inf")}, {"n": 2.7}, {"n": 10**40}, {"f": float("nan")}, {"f": float("-inf")},
     {"f": 10**40}, {"n": "99999999999"}],
)
def test_validate_rejects_odd_numbers(raw):
    with pytest.raises(options.OptionError):
        options.validate(OPTS[:1] + OPTS[6:], raw)


def test_validate_accepts_integral_float():
    assert options.validate(OPTS[:1], {"n": 4.0}) == {"n": 4}


def test_one_sided_range_messages():
    only_max = (spec.Opt("a", "A", "int", max=5),)
    only_min = (spec.Opt("b", "B", "int", min=2),)
    with pytest.raises(options.OptionError, match="at most 5"):
        options.validate(only_max, {"a": 9})
    with pytest.raises(options.OptionError, match="at least 2"):
        options.validate(only_min, {"b": 1})


def test_whitespace_pages_is_default_and_unknown_is_generic():
    assert options.validate(OPTS[3:4], {"pg": "   "}) == {"pg": ""}
    with pytest.raises(options.OptionError) as ei:
        options.validate(OPTS[:1], {"secret-key": 1})
    assert str(ei.value) == "Unknown option." and "secret" not in str(ei.value)


def test_long_password_and_c1_controls_rejected():
    with pytest.raises(options.OptionError):
        options.validate(OPTS[2:3], {"pw": "x" * 129})
    for ch in ("\x85", "\u2028"):
        with pytest.raises(options.OptionError):
            options.validate(OPTS[5:6], {"t": "a" + ch})


def test_pages_reject_unicode_digits_and_pluralise():
    with pytest.raises(pages.PageSpecError):
        pages.parse("\u0663")
    with pytest.raises(ConversionError, match="1 page\\."):
        pages.resolve("2", 1)


def test_open_pdf_too_many_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfio, "MAX_PAGES", 2)
    with pytest.raises(ConversionError, match="more than 2 pages"):
        pdfio.open_pdf(make_pdf(tmp_path / "m.pdf", 3))


def test_make_zip_rejects_duplicate_names(tmp_path):
    a = tmp_path / "a"
    a.write_bytes(b"1")
    with pytest.raises(ValueError):
        pdfio.make_zip([(a, "x.pdf"), (a, "x.pdf")], tmp_path / "o.zip")
