import pytest

from app import pipeline, registry
from app.errors import ConversionError


def _writer(text, warn=None):
    def fn(src, dst, options):
        dst.write_text(text)
        return [warn] if warn else []

    return fn


def test_chains_hops_reports_progress_and_cleans_up(tmp_path, monkeypatch):
    monkeypatch.setattr(
        registry,
        "_ROUTES",
        {("csv", "json"): _writer("mid"), ("json", "xml"): _writer("final", "from second hop")},
    )
    src = tmp_path / "in.csv"
    src.write_text("a,b")
    progress = []
    result = pipeline.convert_file(src, "csv", "xml", tmp_path, {}, progress.append)
    assert result.path == tmp_path / "out.xml"
    assert result.path.read_text() == "final"
    assert "from second hop" in result.warnings
    assert progress == [50, 100]
    assert not (tmp_path / "work").exists()


def test_no_route_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {})
    with pytest.raises(ConversionError, match="can't convert"):
        pipeline.convert_file(tmp_path / "in.csv", "csv", "png", tmp_path)


def test_missing_output_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "_ROUTES", {("csv", "json"): lambda s, d, o: []})
    with pytest.raises(ConversionError, match="no output"):
        pipeline.convert_file(tmp_path / "in.csv", "csv", "json", tmp_path)


def test_bad_option_becomes_conversion_error(tmp_path, monkeypatch):
    def fn(src, dst, options):
        int(options["page"])
        return []

    monkeypatch.setattr(registry, "_ROUTES", {("csv", "json"): fn})
    with pytest.raises(ConversionError) as ei:
        pipeline.convert_file(tmp_path / "in.csv", "csv", "json", tmp_path, {"page": "abc"})
    assert str(ei.value) == "Could not convert this file. It may be corrupt or unsupported."
    assert "abc" not in str(ei.value)


def test_raw_exception_text_not_exposed(tmp_path, monkeypatch):
    def fn(src, dst, options):
        raise OSError("secret /srv/x/y")

    monkeypatch.setattr(registry, "_ROUTES", {("csv", "json"): fn})
    with pytest.raises(ConversionError) as ei:
        pipeline.convert_file(tmp_path / "in.csv", "csv", "json", tmp_path)
    assert "secret" not in str(ei.value) and "/srv" not in str(ei.value)
