import csv
import json

import pytest

import app.converters  # noqa: F401
from app import pipeline, registry
from app.errors import ConversionError
from tests.helpers import needs


def convert(tmp_path, src_name, content, src_fmt, dst_fmt, options=None):
    src = tmp_path / src_name
    src.write_text(content, encoding="utf-8") if isinstance(content, str) else src.write_bytes(content)
    out = tmp_path / f"job_{dst_fmt}"
    out.mkdir(exist_ok=True)
    return pipeline.convert_file(src, src_fmt, dst_fmt, out, options)


def test_csv_to_json(tmp_path):
    r = convert(tmp_path, "in.csv", "name,age\nAda,36\nLin,29\n", "csv", "json")
    assert json.loads(r.path.read_text(encoding="utf-8")) == [
        {"name": "Ada", "age": "36"},
        {"name": "Lin", "age": "29"},
    ]


def test_json_to_csv_with_nested_value_warns(tmp_path):
    r = convert(tmp_path, "in.json", '[{"a": 1, "b": {"x": 2}}, {"a": 3, "c": "z"}]', "json", "csv")
    rows = list(csv.DictReader(r.path.open(encoding="utf-8")))
    assert rows[0]["a"] == "1" and rows[0]["b"] == '{"x": 2}'
    assert rows[1]["c"] == "z"
    assert any("Nested" in w for w in r.warnings)


def test_json_that_is_not_a_table_is_rejected(tmp_path):
    with pytest.raises(ConversionError, match="list of objects"):
        convert(tmp_path, "in.json", "[1, 2, 3]", "json", "csv")


def test_invalid_json_is_rejected(tmp_path):
    with pytest.raises(ConversionError, match="Invalid JSON"):
        convert(tmp_path, "in.json", "{nope", "json", "csv")


def test_csv_xlsx_csv_roundtrip_keeps_leading_zeros(tmp_path):
    original = "id,city\n007,Tirana\n010,Prishtina\n"
    xlsx = convert(tmp_path, "in.csv", original, "csv", "xlsx")
    back = pipeline.convert_file(xlsx.path, "xlsx", "csv", tmp_path / "job_csv")
    assert back.path.read_text(encoding="utf-8").replace("\r\n", "\n") == original


def test_xlsx_with_two_sheets_warns(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    wb.active.append(["a"])
    wb.create_sheet("Second").append(["b"])
    src = tmp_path / "in.xlsx"
    wb.save(src)
    out = tmp_path / "o"
    out.mkdir()
    r = pipeline.convert_file(src, "xlsx", "csv", out)
    assert any("2 sheets" in w for w in r.warnings)


def test_xml_json_xml_roundtrip(tmp_path):
    xml = '<root><item id="1">A</item><item id="2">B</item></root>'
    j = convert(tmp_path, "in.xml", xml, "xml", "json")
    back = pipeline.convert_file(j.path, "json", "xml", tmp_path / "job_xml")
    assert registry.direct("xml", "json") is not None
    assert 'id="1"' in back.path.read_text(encoding="utf-8") and ">B<" in back.path.read_text(encoding="utf-8")


def test_json_list_to_xml_wraps_in_root(tmp_path):
    r = convert(tmp_path, "in.json", "[1, 2]", "json", "xml")
    assert "<root>" in r.path.read_text(encoding="utf-8")
    assert any("root" in w for w in r.warnings)


def test_json_to_xlsx_chains_through_csv(tmp_path):
    r = convert(tmp_path, "in.json", '[{"a": 1}]', "json", "xlsx")
    assert r.path.suffix == ".xlsx" and r.path.stat().st_size > 0


@needs("soffice")
def test_xlsx_to_ods_and_back(tmp_path):
    x = convert(tmp_path, "in.csv", "a,b\n1,2\n", "csv", "xlsx")
    ods = pipeline.convert_file(x.path, "xlsx", "ods", tmp_path / "job_ods")
    assert ods.path.read_bytes()[:2] == b"PK"
    back = pipeline.convert_file(ods.path, "ods", "xlsx", tmp_path / "job_x2")
    assert back.path.read_bytes()[:2] == b"PK"


# ---- hostile input / robustness ----
import logging  # noqa: E402

from app.converters import data as data_mod  # noqa: E402


def _fail(tmp_path, name, content, src_fmt, dst_fmt):
    with pytest.raises(ConversionError) as ei:
        convert(tmp_path, name, content, src_fmt, dst_fmt)
    return str(ei.value)


@pytest.mark.parametrize(
    "name,content,src,dst",
    [
        ("in.csv", b"a,b\n\xff\xfe\x00bad\n", "csv", "json"),
        ("in.csv", b"a,b\n\xff\xfe\x00bad\n", "csv", "xlsx"),
        ("in.json", "[" * 100000 + "]" * 100000, "json", "csv"),
        ("in.json", "[" * 100000 + "]" * 100000, "json", "xml"),
        ("in.json", '[{"a": ' + "1" * 5000 + "}]", "json", "csv"),
        ("in.json", b"\xff\xfe\x00", "json", "csv"),
        ("in.json", '[{"a": "\\ud800"}]', "json", "csv"),
        ("in.xlsx", b"this is not a zip", "xlsx", "csv"),
        ("in.xml", "<a><b></a>", "xml", "json"),
        ("in.xml", "<a>" * 20000 + "</a>" * 20000, "xml", "json"),
    ],
)
def test_hostile_inputs_give_friendly_errors(tmp_path, name, content, src, dst):
    msg = _fail(tmp_path, name, content, src, dst)
    assert str(tmp_path) not in msg
    for bad in ("Traceback", "Error(", "line 1", "\\", "/"):
        assert bad not in msg


def test_csv_parse_error_message_is_not_utf8_claim(tmp_path):
    msg = _fail(tmp_path, "in.csv", "a\n" + "x" * 200000 + "\n", "csv", "json")
    assert "could not be read" in msg


def test_empty_workbook_is_rejected(tmp_path, monkeypatch):
    class Empty:
        worksheets: list = []

        def close(self):
            pass

    monkeypatch.setattr(data_mod.openpyxl, "load_workbook", lambda *a, **k: Empty())
    src = tmp_path / "e.xlsx"
    src.write_bytes(b"PK")
    out = tmp_path / "o"
    out.mkdir()
    with pytest.raises(ConversionError, match="no sheets"):
        pipeline.convert_file(src, "xlsx", "csv", out)


def test_row_cap_enforced(tmp_path, monkeypatch):
    monkeypatch.setattr(data_mod, "MAX_TABLE_ROWS", 3)
    msg = _fail(tmp_path, "in.csv", "a\n1\n2\n3\n4\n", "csv", "xlsx")
    assert "too large" in msg


def test_cell_cap_enforced_for_xlsx(tmp_path, monkeypatch):
    import openpyxl

    wb = openpyxl.Workbook()
    for _ in range(5):
        wb.active.append([1, 2, 3])
    src = tmp_path / "w.xlsx"
    wb.save(src)
    monkeypatch.setattr(data_mod, "MAX_TABLE_CELLS", 6)
    out = tmp_path / "o"
    out.mkdir()
    with pytest.raises(ConversionError, match="too large"):
        pipeline.convert_file(src, "xlsx", "csv", out)


def test_formula_like_text_stays_text_roundtrip(tmp_path):
    original = "a,b,c,d\n=1+1,+2,-3,@x\n"
    xlsx = convert(tmp_path, "in.csv", original, "csv", "xlsx")
    import openpyxl

    ws = openpyxl.load_workbook(xlsx.path).active
    assert all(c.data_type == "s" for c in ws[2])
    back = pipeline.convert_file(xlsx.path, "xlsx", "csv", tmp_path / "job_csv")
    assert back.path.read_text(encoding="utf-8").replace("\r\n", "\n") == original


def test_illegal_xlsx_character_is_friendly(tmp_path):
    msg = _fail(tmp_path, "in.csv", "a\n\x01bad\n", "csv", "xlsx")
    assert "characters" in msg


def test_errors_are_logged_server_side(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        _fail(tmp_path, "in.json", "{nope", "json", "csv")
    assert any("json parse failed" in r.message for r in caplog.records)


def test_csv_blank_lines_and_ragged_rows_match_dictreader(tmp_path):
    r = convert(tmp_path, "in.csv", "a,b\n\n1\n2,3,4\n", "csv", "json")
    assert json.loads(r.path.read_text(encoding="utf-8")) == [
        {"a": "1", "b": None},
        {"a": "2", "b": "3", "null": ["4"]},
    ]
