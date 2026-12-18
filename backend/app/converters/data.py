import csv
import json
import zipfile
from pathlib import Path
from xml.parsers.expat import ExpatError

import openpyxl
import xmltodict
from openpyxl.utils.exceptions import InvalidFileException

from app.errors import ConversionError
from app.registry import route
from app.tools import soffice_convert


@route("csv", "json")
def csv_to_json(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        with src.open(newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ConversionError("This CSV file could not be read as UTF-8 text.") from exc
    dst.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return []


@route("json", "csv")
def json_to_csv(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        data = json.loads(src.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ConversionError("Invalid JSON: the file could not be parsed.") from exc
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise ConversionError("JSON must be an object or a list of objects to become a table.")
    fields: list[str] = []
    for row in data:
        for key in row:
            if key not in fields:
                fields.append(key)
    nested = False
    with dst.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in data:
            clean = {}
            for k, v in row.items():
                if isinstance(v, (dict, list)):
                    nested = True
                    v = json.dumps(v, ensure_ascii=False)
                clean[k] = v
            writer.writerow(clean)
    return ["Nested values were stored as JSON text inside their cells."] if nested else []


@route("csv", "xlsx")
def csv_to_xlsx(src: Path, dst: Path, options: dict) -> list[str]:
    wb = openpyxl.Workbook()
    ws = wb.active
    try:
        with src.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.reader(f):
                ws.append(row)  # kept as text so values like 007 are not changed
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ConversionError("This CSV file could not be read as UTF-8 text.") from exc
    wb.save(dst)
    return []


@route("xlsx", "csv")
def xlsx_to_csv(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    except (zipfile.BadZipFile, InvalidFileException, KeyError, OSError, ValueError) as exc:
        raise ConversionError("This file is not a valid Excel workbook.") from exc
    try:
        ws = wb.worksheets[0]
        with dst.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            for row in ws.iter_rows(values_only=True):
                writer.writerow(["" if v is None else v for v in row])
        count = len(wb.worksheets)
        return [f"The workbook has {count} sheets; only '{ws.title}' was exported."] if count > 1 else []
    finally:
        wb.close()


@route("xlsx", "ods")
def xlsx_to_ods(src: Path, dst: Path, options: dict) -> list[str]:
    soffice_convert(src, dst)
    return []


@route("ods", "xlsx")
def ods_to_xlsx(src: Path, dst: Path, options: dict) -> list[str]:
    soffice_convert(src, dst)
    return []


@route("xml", "json")
def xml_to_json(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        data = xmltodict.parse(src.read_bytes())
    except ExpatError as exc:
        raise ConversionError("Invalid XML: the file could not be parsed.") from exc
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return []


@route("json", "xml")
def json_to_xml(src: Path, dst: Path, options: dict) -> list[str]:
    try:
        data = json.loads(src.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ConversionError("Invalid JSON: the file could not be parsed.") from exc
    warnings: list[str] = []
    if not (isinstance(data, dict) and len(data) == 1 and not isinstance(next(iter(data.values())), list)):
        data = {"root": {"item": data}} if isinstance(data, list) else {"root": data}
        warnings.append("XML needs a single top element, so the data was wrapped in <root>.")
    try:
        dst.write_text(xmltodict.unparse(data, pretty=True), encoding="utf-8")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ConversionError("This JSON can't be written as XML.") from exc
    return warnings
