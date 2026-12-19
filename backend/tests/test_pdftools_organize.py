import subprocess
import sys
import zipfile

import pikepdf
import pytest

from app.errors import ConversionError
from app.pdftools import organize, spec  # noqa: F401
from tests.pdf_helpers import make_pdf, page_count, page_markers  # noqa: F401


def run(tool_id, files, out_dir, **opts):
    tool = spec.get(tool_id)
    from app.pdftools import options as o

    return tool.run(files, out_dir, o.validate(tool.options, opts), lambda p: None)


def test_merge_keeps_order(tmp_path):
    a, b = make_pdf(tmp_path / "a.pdf", 2), make_pdf(tmp_path / "b.pdf", 3)
    res = run("merge", [b, a], tmp_path)
    assert page_markers(res.path) == [1, 2, 3, 1, 2]


def test_merge_rejects_encrypted(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 1)
    enc = tmp_path / "e.pdf"
    with pikepdf.open(a) as p:
        p.save(enc, encryption=pikepdf.Encryption(user="x", owner="x", R=6))
    with pytest.raises(ConversionError, match="password"):
        run("merge", [a, enc], tmp_path)


def test_split_ranges_zip(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 6)
    res = run("split", [src], tmp_path, mode="ranges", ranges="1-2,4,6-")
    assert res.path.suffix == ".zip"
    with zipfile.ZipFile(res.path) as z:
        assert z.namelist() == ["part-01.pdf", "part-02.pdf", "part-03.pdf"]
        z.extractall(tmp_path / "x")
    assert [page_markers(tmp_path / "x" / f"part-0{i}.pdf") for i in (1, 2, 3)] == [[1, 2], [4], [6]]


def test_split_every_and_single_result_is_pdf(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 5)
    res = run("split", [src], tmp_path, mode="every", every=2)
    with zipfile.ZipFile(res.path) as z:
        assert len(z.namelist()) == 3
    one = run("split", [src], tmp_path, mode="ranges", ranges="2-3")
    assert one.path.suffix == ".pdf" and page_markers(one.path) == [2, 3]


def test_split_requires_ranges(tmp_path):
    with pytest.raises(ConversionError, match="pages"):
        run("split", [make_pdf(tmp_path / "s.pdf", 3)], tmp_path, mode="ranges")


def test_remove_and_extract(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 5)
    assert page_markers(run("remove-pages", [src], tmp_path, pages="2,4").path) == [1, 3, 5]
    assert page_markers(run("extract-pages", [src], tmp_path, pages="5,1-2").path) == [5, 1, 2]
    with pytest.raises(ConversionError, match="every page"):
        run("remove-pages", [src], tmp_path, pages="1-5")
    with pytest.raises(ConversionError, match="5 pages"):
        run("extract-pages", [src], tmp_path, pages="9")


def test_organize_order_and_rotation(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 4)
    res = run("organize", [src], tmp_path, order="3,1,4", rotations="1:90,4:-90")
    assert page_markers(res.path) == [3, 1, 4]
    with pikepdf.open(res.path) as p:
        assert [int(pg.get("/Rotate", 0)) % 360 for pg in p.pages] == [0, 90, 270]


def test_organize_bad_rotations(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 2)
    with pytest.raises(ConversionError):
        run("organize", [src], tmp_path, rotations="1:45")
    with pytest.raises(ConversionError):
        run("organize", [src], tmp_path, rotations="9:90")


def test_rotate_all_and_some(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 3)
    with pikepdf.open(run("rotate", [src], tmp_path, angle="90").path) as p:
        assert [int(pg.get("/Rotate", 0)) for pg in p.pages] == [90, 90, 90]
    with pikepdf.open(run("rotate", [src], tmp_path, angle="180", pages="2").path) as p:
        assert [int(pg.get("/Rotate", 0)) for pg in p.pages] == [0, 180, 0]


def test_page_content_not_reencoded(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 2)
    res = run("extract-pages", [src], tmp_path, pages="2")
    assert page_markers(res.path) == [2]  # text still extractable = content stream untouched


def test_registration_metadata():
    assert spec.get("merge").ordered and spec.get("merge").min_files == 2 and spec.get("merge").max_files == 20
    assert {"merge", "split", "remove-pages", "extract-pages", "organize", "rotate"} <= set(spec.TOOLS)


def test_worker_import_alone_registers_tools():
    """The worker imports only app.tasks; tool modules must still register."""
    code = "import app.tasks; from app.pdftools import spec; print(','.join(sorted(spec.TOOLS)))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    ids = set(out.split(","))
    assert {"merge", "split", "remove-pages", "extract-pages", "organize", "rotate"} <= ids
