"""Linked-content leak checks against real LibreOffice (skipped only if soffice is missing).

Each document links to a local file holding a known secret; the converted output must not contain it
(the cached placeholder must survive instead).
"""
import re
import subprocess
from pathlib import Path

import pytest

from app import tools
from tests.helpers import needs

SECRET = "TOPSECRETLINKEDCONTENT"
NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
      'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
      'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
      'xmlns:xlink="http://www.w3.org/1999/xlink" office:version="1.2"')


def _fods(path: Path, body: str) -> Path:
    path.write_text(f'<?xml version="1.0"?><office:document {NS} '
                    f'office:mimetype="application/vnd.oasis.opendocument.spreadsheet"><office:body>'
                    f"<office:spreadsheet>{body}</office:spreadsheet></office:body></office:document>", encoding="utf-8")
    return path


def _fodt(path: Path, body: str) -> Path:
    path.write_text(f'<?xml version="1.0"?><office:document {NS} '
                    f'office:mimetype="application/vnd.oasis.opendocument.text"><office:body>'
                    f"<office:text>{body}</office:text></office:body></office:document>", encoding="utf-8")
    return path


def _plain(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _secret_files(tmp_path: Path):
    txt = tmp_path / "secret.txt"
    txt.write_text(SECRET + "\n")
    csv_ = tmp_path / "secret.csv"
    csv_.write_text(SECRET + "\n")
    ods_src = _fods(tmp_path / "secretsrc.fods",
                    '<table:table table:name="Sheet1"><table:table-row><table:table-cell office:value-type="string">'
                    f"<text:p>{SECRET}</text:p></table:table-cell></table:table-row></table:table>")
    tools.soffice_convert(ods_src, tmp_path / "secret.ods")
    return txt, csv_, tmp_path / "secret.ods"


def _calc_linked(tmp_path: Path) -> Path:
    txt, csv_, ods = _secret_files(tmp_path)
    cell = lambda v: (f'<table:table-cell office:value-type="string" office:string-value="{v}"><text:p>{v}</text:p></table:table-cell>')  # noqa: E731
    return _fods(
        tmp_path / "linked.fods",
        '<table:table table:name="Sheet1"><table:table-row>'
        f'<table:table-cell table:formula="of:=[\'{ods.as_uri()}\'#$Sheet1.A1]" office:value-type="string" '
        'office:string-value="CACHED"><text:p>CACHED</text:p></table:table-cell></table:table-row></table:table>'
        f'<table:table table:name="Linked"><table:table-source xlink:type="simple" xlink:href="{csv_.as_uri()}" '
        'table:filter-name="Text - txt - csv (StarCalc)" table:filter-options="44,34,76,1" '
        f'table:mode="copy-results-only"/><table:table-row>{cell("STALE")}</table:table-row></table:table>',
    )


@needs("soffice")
@pytest.mark.parametrize("dst", ["csv", "ods", "xlsx", "fods"])
def test_calc_external_references_are_not_refreshed(tmp_path, dst):
    src = _calc_linked(tmp_path)
    out = tmp_path / f"out.{dst}"
    tools.soffice_convert(src, out)
    if dst in ("ods", "xlsx"):  # binary containers: re-export to flat XML to read them
        flat = tmp_path / "flat.fods"
        tools.soffice_convert(out, flat)
        out = flat
    assert SECRET not in _plain(out)


@needs("soffice")
def test_calc_xlsx_with_external_link_is_not_refreshed(tmp_path):
    src = _calc_linked(tmp_path)
    xlsx = tmp_path / "linked.xlsx"
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(tmp_path), str(src)],
                   capture_output=True, check=True, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    out = tmp_path / "from_xlsx.csv"
    tools.soffice_convert(xlsx, out)
    assert SECRET not in _plain(out)
    ods = tmp_path / "from_xlsx.ods"
    tools.soffice_convert(xlsx, ods)
    flat = tmp_path / "flat.fods"
    tools.soffice_convert(ods, flat)
    assert SECRET not in _plain(flat)


@needs("soffice")
@pytest.mark.parametrize("dst", ["txt", "odt", "fodt", "docx"])
def test_writer_linked_sections_are_not_refreshed(tmp_path, dst):
    txt, _csv, _ods = _secret_files(tmp_path)
    secret_doc = _fodt(tmp_path / "secretdoc.fodt", f"<text:p>{SECRET}</text:p>")
    src = _fodt(
        tmp_path / "linked.fodt",
        f'<text:section text:name="S1"><text:section-source xlink:href="{secret_doc.as_uri()}#S1" '
        'xlink:type="simple" xlink:show="embed"/><text:p>STALEDOC</text:p></text:section>'
        f'<text:section text:name="S2"><text:section-source xlink:href="{txt.as_uri()}" xlink:type="simple" '
        'xlink:show="embed" text:filter-name="Text"/><text:p>STALETXT</text:p></text:section>',
    )
    out = tmp_path / f"out.{dst}"
    tools.soffice_convert(src, out)
    if dst in ("odt", "docx"):
        flat = tmp_path / "flat.fodt"
        tools.soffice_convert(out, flat)
        out = flat
    assert SECRET not in _plain(out)


@needs("soffice")
@needs("pdftotext")
def test_writer_linked_sections_not_in_pdf(tmp_path):
    txt, _csv, _ods = _secret_files(tmp_path)
    src = _fodt(tmp_path / "linked.fodt",
                f'<text:section text:name="S2"><text:section-source xlink:href="{txt.as_uri()}" '
                'xlink:type="simple" xlink:show="embed" text:filter-name="Text"/><text:p>STALETXT</text:p></text:section>')
    pdf = tmp_path / "out.pdf"
    tools.soffice_convert(src, pdf)
    text = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout
    assert SECRET not in text
    assert re.search(r"STALETXT", text)
