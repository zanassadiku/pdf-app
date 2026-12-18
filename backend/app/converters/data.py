import csv
import json
import logging
import zipfile
from pathlib import Path
from xml.parsers.expat import ExpatError

import openpyxl
import xmltodict
from openpyxl.cell import WriteOnlyCell
from openpyxl.utils.exceptions import InvalidFileException

from app.errors import ConversionError
from app.registry import route
from app.tools import soffice_convert

log = logging.getLogger(__name__)

MAX_TABLE_ROWS = 1_000_000
MAX_TABLE_CELLS = 5_000_000
MAX_INPUT_BYTES = 200 * 1024 * 1024

_BAD_JSON = "Invalid JSON: the file could not be parsed."
_BAD_CSV = "This CSV file could not be read; check that it is UTF-8 text with a valid layout."
_TOO_BIG = "This table is too large to convert."
_DEEP = "This data is nested too deeply or contains numbers that are too large to convert."


def _check_size(src: Path) -> None:
    if src.stat().st_size > MAX_INPUT_BYTES:
        raise ConversionError(_TOO_BIG)


def _load_json(src: Path):
    try:
        return json.loads(src.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        log.warning("json parse failed: %s", exc)
        raise ConversionError(_BAD_JSON) from exc
    except (RecursionError, ValueError) as exc:
        log.warning("json parse rejected: %s", exc)
        raise ConversionError(_DEEP) from exc


def _read_csv_rows(src: Path):
    """Yield CSV rows, enforcing row and cell caps."""
    _check_size(src)
    rows = cells = 0
    try:
        with src.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.reader(f):
                rows += 1
                cells += len(row)
                if rows > MAX_TABLE_ROWS or cells > MAX_TABLE_CELLS:
                    raise ConversionError(_TOO_BIG)
                yield row
    except UnicodeDecodeError as exc:
        log.warning("csv decode failed: %s", exc)
        raise ConversionError("This CSV file is not valid UTF-8 text.") from exc
    except csv.Error as exc:
        log.warning("csv parse failed: %s", exc)
        raise ConversionError(_BAD_CSV) from exc
    except MemoryError as exc:
        raise ConversionError(_TOO_BIG) from exc


def _unique_headers(header: list[str]) -> tuple[list[str], bool]:
    """Rename repeated column names (a, a -> a, a_2) so dict keys never silently overwrite each other."""
    seen: set[str] = set(header)
    used: set[str] = set()
    out, renamed = [], False
    for name in header:
        if name not in used:
            used.add(name)
            out.append(name)
            continue
        n = 2
        while f"{name}_{n}" in seen or f"{name}_{n}" in used:
            n += 1
        new = f"{name}_{n}"
        used.add(new)
        out.append(new)
        renamed = True
    return out, renamed


@route("csv", "json")
def csv_to_json(src: Path, dst: Path, options: dict) -> list[str]:
    reader = _read_csv_rows(src)
    header = next(reader, None)
    rows = []
    warnings: list[str] = []
    if header is not None:
        header, renamed = _unique_headers(header)
        if renamed:
            warnings.append("Some columns had the same name; the repeats were renamed (name_2, name_3, ...).")
        for row in reader:
            if not row:
                continue  # DictReader skips blank lines
            # same shape as csv.DictReader: short rows -> None, extras under None
            d = dict(zip(header, row))
            if len(row) < len(header):
                for k in header[len(row):]:
                    d[k] = None
            if len(row) > len(header):
                d[None] = row[len(header):]
            rows.append(d)
    try:
        text = json.dumps(rows, ensure_ascii=False, indent=2)
        dst.write_text(text, encoding="utf-8")
    except (RecursionError, ValueError, UnicodeEncodeError, MemoryError) as exc:
        log.warning("json write failed: %s", exc)
        raise ConversionError(_DEEP) from exc
    return warnings


@route("json", "csv")
def json_to_csv(src: Path, dst: Path, options: dict) -> list[str]:
    _check_size(src)
    data = _load_json(src)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise ConversionError("JSON must be an object or a list of objects to become a table.")
    if len(data) > MAX_TABLE_ROWS:
        raise ConversionError(_TOO_BIG)
    fields = list(dict.fromkeys(k for row in data for k in row))
    if len(fields) * len(data) > MAX_TABLE_CELLS:
        raise ConversionError(_TOO_BIG)
    nested = False
    try:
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
    except (RecursionError, ValueError, UnicodeEncodeError, MemoryError) as exc:
        log.warning("csv write failed: %s", exc)
        raise ConversionError(_DEEP) from exc
    return ["Nested values were stored as JSON text inside their cells."] if nested else []


@route("csv", "xlsx")
def csv_to_xlsx(src: Path, dst: Path, options: dict) -> list[str]:
    # write-only workbook: rows are streamed to disk instead of building every cell in memory
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet()
    try:
        for row in _read_csv_rows(src):
            cells = []
            for value in row:
                cell = WriteOnlyCell(ws, value=value)
                cell.data_type = "s"  # always text: keeps 007 and "=1+1" from being reinterpreted
                cells.append(cell)
            ws.append(cells)
        wb.save(dst)
    except ConversionError:
        raise
    except openpyxl.utils.exceptions.IllegalCharacterError as exc:
        log.warning("xlsx illegal character: %s", exc)
        raise ConversionError("This CSV contains characters that can't be stored in a spreadsheet.") from exc
    except (OSError, ValueError, MemoryError) as exc:
        log.warning("xlsx write failed: %s", exc)
        raise ConversionError("The spreadsheet could not be written.") from exc
    return []


@route("xlsx", "csv")
def xlsx_to_csv(src: Path, dst: Path, options: dict) -> list[str]:
    _check_size(src)
    try:
        wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    except (zipfile.BadZipFile, InvalidFileException, KeyError, OSError, ValueError) as exc:
        log.warning("xlsx open failed: %s", exc)
        raise ConversionError("This file is not a valid Excel workbook.") from exc
    except Exception as exc:  # noqa: BLE001 - openpyxl raises many types on corrupt input
        log.warning("xlsx open failed: %r", exc)
        raise ConversionError("This file is not a valid Excel workbook.") from exc
    try:
        if not wb.worksheets:
            raise ConversionError("This workbook has no sheets.")
        ws = wb.worksheets[0]
        rows = cells = 0
        with dst.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            for row in ws.iter_rows(values_only=True):
                rows += 1
                cells += len(row)
                if rows > MAX_TABLE_ROWS or cells > MAX_TABLE_CELLS:
                    raise ConversionError(_TOO_BIG)
                writer.writerow(["" if v is None else v for v in row])
        count = len(wb.worksheets)
        return [f"The workbook has {count} sheets; only '{ws.title}' was exported."] if count > 1 else []
    except ConversionError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("xlsx read failed: %r", exc)
        raise ConversionError("This Excel workbook could not be read.") from exc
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
    _check_size(src)
    try:
        data = xmltodict.parse(src.read_bytes())
    except ExpatError as exc:
        log.warning("xml parse failed: %s", exc)
        raise ConversionError("Invalid XML: the file could not be parsed.") from exc
    except (RecursionError, MemoryError) as exc:
        raise ConversionError(_DEEP) from exc
    try:
        dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except (RecursionError, ValueError, UnicodeEncodeError, MemoryError) as exc:
        log.warning("json write failed: %s", exc)
        raise ConversionError(_DEEP) from exc
    return []


@route("json", "xml")
def json_to_xml(src: Path, dst: Path, options: dict) -> list[str]:
    _check_size(src)
    data = _load_json(src)
    warnings: list[str] = []
    if not (isinstance(data, dict) and len(data) == 1 and not isinstance(next(iter(data.values())), list)):
        data = {"root": {"item": data}} if isinstance(data, list) else {"root": data}
        warnings.append("XML needs a single top element, so the data was wrapped in <root>.")
    try:
        dst.write_text(xmltodict.unparse(data, pretty=True), encoding="utf-8")
    except (RecursionError, MemoryError) as exc:
        raise ConversionError(_DEEP) from exc
    except (ValueError, TypeError, AttributeError, UnicodeEncodeError) as exc:
        log.warning("xml write failed: %s", exc)
        raise ConversionError("This JSON can't be written as XML.") from exc
    return warnings
