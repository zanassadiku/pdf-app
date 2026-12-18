from app.fidelity import path_warnings, static_warnings


def test_png_to_jpg_warns_lossy_and_transparency():
    text = " ".join(static_warnings("png", "jpg"))
    assert "lossy" in text and "white" in text


def test_lossy_to_lossy_warns_reencode():
    assert any("re-encodes" in w for w in static_warnings("jpg", "gif"))


def test_spreadsheet_to_csv_warns_first_sheet():
    assert any("first sheet" in w for w in static_warnings("xlsx", "csv"))


def test_lossless_pair_has_no_warnings():
    assert static_warnings("docx", "odt") == []
    assert static_warnings("flac", "wav") == []


def test_path_warnings_dedupes_and_merges():
    warnings = path_warnings(["docx", "pdf", "txt"])
    assert any("Plain text" in w for w in warnings)
    assert len(warnings) == len(set(warnings))
