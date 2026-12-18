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
