import zipfile

import pytest

from app.formats import FORMATS, detect_format

PAD = b"\x00" * 64


def _write(tmp_path, name, data):
    p = tmp_path / "upload.tmp"
    p.write_bytes(data)
    return p, name


@pytest.mark.parametrize(
    "data,filename,expected",
    [
        (b"%PDF-1.7\n" + PAD, "x.pdf", "pdf"),
        (b"\x89PNG\r\n\x1a\n" + PAD, "x.png", "png"),
        (b"\xff\xd8\xff\xe0" + PAD, "x.jpeg", "jpg"),
        (b"GIF89a" + PAD, "x.gif", "gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 " + PAD, "x.webp", "webp"),
        (b"RIFF\x00\x00\x00\x00WAVEfmt " + PAD, "x.wav", "wav"),
        (b"II*\x00" + PAD, "x.tif", "tiff"),
        (b"fLaC" + PAD, "x.flac", "flac"),
        (b"ID3\x03" + PAD, "x.mp3", "mp3"),
        (b"\x1a\x45\xdf\xa3" + PAD, "x.mkv", "mkv"),
        (b"\x00\x00\x00\x18ftypheic" + PAD, "x.heic", "heic"),
        (b"\x00\x00\x00\x14ftypqt  " + PAD, "x.mov", "mov"),
        (b"\x00\x00\x00\x18ftypisom" + PAD, "x.mp4", "mp4"),
        (b"a,b\n1,2\n", "x.csv", "csv"),
        (b'{"a": 1}', "x.json", "json"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "x.svg", "svg"),
        (b"# Title\n", "notes.markdown", "md"),
    ],
)
def test_detects_by_content(tmp_path, data, filename, expected):
    path, name = _write(tmp_path, filename, data)
    assert detect_format(path, name) == expected


def test_content_wins_over_extension(tmp_path):
    path, name = _write(tmp_path, "photo.jpg", b"\x89PNG\r\n\x1a\n" + PAD)
    assert detect_format(path, name) == "png"


def test_mov_extension_disambiguates_isobmff(tmp_path):
    path, name = _write(tmp_path, "clip.mov", b"\x00\x00\x00\x18ftypisom" + PAD)
    assert detect_format(path, name) == "mov"


def test_zip_containers_detected_by_inner_files(tmp_path):
    cases = {
        "docx": {"word/document.xml": "<w/>"},
        "xlsx": {"xl/workbook.xml": "<w/>"},
        "odt": {"mimetype": "application/vnd.oasis.opendocument.text"},
        "ods": {"mimetype": "application/vnd.oasis.opendocument.spreadsheet"},
        "epub": {"mimetype": "application/epub+zip"},
    }
    for fmt, members in cases.items():
        p = tmp_path / f"{fmt}.zip"
        with zipfile.ZipFile(p, "w") as z:
            for n, c in members.items():
                z.writestr(n, c)
        assert detect_format(p, "whatever.bin") == fmt


def test_unknown_inputs_rejected(tmp_path):
    p, n = _write(tmp_path, "x.csv", b"\xff\xfe\x00\x01\x80\x81garbage")
    assert detect_format(p, n) is None  # not valid UTF-8 text
    p, n = _write(tmp_path, "x.bin", b"just text")
    assert detect_format(p, n) is None  # unknown extension
    p2 = tmp_path / "plain.zip"
    with zipfile.ZipFile(p2, "w") as z:
        z.writestr("hello.txt", "hi")
    assert detect_format(p2, "plain.zip") is None  # a zip that is not an office file


def test_every_format_has_mime_and_category():
    assert all(f.mime and f.category for f in FORMATS.values())
    assert FORMATS["jpg"].lossy and not FORMATS["png"].lossy


def test_zip_with_huge_mimetype_member_returns_none(tmp_path, monkeypatch):
    p = tmp_path / "bomb.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", b"\x00" * (10 * 1024 * 1024))
    reads = []
    orig = zipfile.ZipFile.read

    def spy(self, name, *a, **k):
        data = orig(self, name, *a, **k)
        reads.append(len(data))
        return data

    monkeypatch.setattr(zipfile.ZipFile, "read", spy)
    assert detect_format(p, "bomb.zip") is None
    assert not reads or max(reads) <= 256


def test_truncated_zip_returns_none(tmp_path):
    full = tmp_path / "ok.zip"
    with zipfile.ZipFile(full, "w") as z:
        z.writestr("word/document.xml", "<w/>" * 100)
    p = tmp_path / "cut.zip"
    p.write_bytes(full.read_bytes()[:40])
    assert p.read_bytes().startswith(b"PK\x03\x04")
    assert detect_format(p, "cut.docx") is None


def test_unsupported_compression_zip_returns_none(tmp_path):
    p = tmp_path / "weird.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
    data = bytearray(p.read_bytes())
    # set compression method to 99 in local and central headers
    for sig, off in ((b"PK\x03\x04", 8), (b"PK\x01\x02", 10)):
        i = data.find(sig)
        data[i + off : i + off + 2] = (99).to_bytes(2, "little")
    p.write_bytes(bytes(data))
    assert detect_format(p, "weird.zip") is None


def test_mp3_frame_sync_detected(tmp_path):
    path, name = _write(tmp_path, "x.mp3", b"\xff\xfb\x90\x00" + PAD)
    assert detect_format(path, name) == "mp3"
