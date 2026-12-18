"""Final-review fixes: timeouts, stale jobs, zip bombs, capacity limits, previews, blocked routes, ..."""
import io
import json
import os
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

import app.converters  # noqa: F401
from app import formats, jobs, pipeline, registry, tasks, tools
from app.config import Settings
from app.errors import ConversionError
from tests.helpers import needs
from tests.test_api import post


# ---------------- I1: process-group kill on any BaseException, job wall-clock budget ----------------

def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # a zombie still answers kill(0); treat it as gone
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


@pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX only")
def test_base_exception_kills_child_process_group(tmp_path):
    """Simulates RQ's SIGALRM-raised JobTimeoutException (a BaseException) while a tool is running."""
    pidfile = tmp_path / "pids"
    code = ("import os,subprocess,sys,time\n"
            "c=subprocess.Popen(['sleep','60'])\n"
            f"open({str(pidfile)!r},'w').write(f'{{os.getpid()}} {{c.pid}}')\n"
            "time.sleep(60)\n")

    class FakeJobTimeout(BaseException):
        pass

    def on_alarm(signum, frame):
        raise FakeJobTimeout

    old = signal.signal(signal.SIGALRM, on_alarm)
    signal.setitimer(signal.ITIMER_REAL, 1.5)
    try:
        with pytest.raises(FakeJobTimeout):
            tools.run([sys.executable, "-c", code], timeout=60)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    parent, child = (int(x) for x in pidfile.read_text().split())
    time.sleep(0.3)
    assert not _pid_alive(parent) and not _pid_alive(child)


def test_job_budget_caps_each_run_and_total():
    t0 = time.monotonic()
    with tools.job_budget(1.0):
        with pytest.raises(tools.ToolTimeoutError):
            tools.run(["sleep", "30"], timeout=300)
        with pytest.raises(tools.ToolTimeoutError, match="out of time"):
            tools.run(["sleep", "30"], timeout=300)  # budget already spent: fails at once
    assert time.monotonic() - t0 < 10
    assert tools.run([sys.executable, "-c", "print(1)"]).stdout.strip() == "1"  # no budget outside the block


def test_tool_stdin_is_closed():
    out = tools.run([sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"], timeout=20).stdout
    assert out.strip() == "''"


def test_undecodable_output_does_not_crash():
    out = tools.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff\\xfeok')"], timeout=20).stdout
    assert out.endswith("ok")


def test_job_timeout_settings_cover_the_longest_chain():
    s = Settings()
    assert s.job_timeout_seconds >= 4 * s.tool_timeout_seconds
    assert s.job_budget_seconds < s.job_timeout_seconds


def _make_job(settings, r, text=b"a,b\n1,2\n"):
    job_id, directory = jobs.allocate(settings)
    (directory / "in.csv").write_bytes(text)
    jobs.create_job(r, settings, job_id, filename="t.csv", src_fmt="csv", dst_fmt="json", options={}, warnings=[])
    return job_id


def test_rq_timeout_marks_job_failed_and_propagates(settings, redis_client, monkeypatch):
    class FakeJobTimeout(BaseException):
        pass

    def boom(*a, **k):
        raise FakeJobTimeout

    monkeypatch.setattr(tasks.pipeline, "convert_file", boom)
    job_id = _make_job(settings, redis_client)
    with pytest.raises(FakeJobTimeout):
        tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "failed" and job["error"] == tasks.TIMEOUT_ERROR
    assert job["output"] == ""


def test_task_runs_conversion_inside_a_budget(settings, redis_client, monkeypatch):
    seen = []
    monkeypatch.setattr(tasks.pipeline, "convert_file",
                        lambda *a, **k: (seen.append(tools._deadline.get()), pipeline.ConversionResult(Path("x.json"), []))[1])
    job_id = _make_job(settings, redis_client)
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    assert seen and seen[0] is not None


# ---------------- I2: stale "processing", zip bombs ----------------

def test_stale_processing_job_is_reported_failed(settings, redis_client):
    job_id = _make_job(settings, redis_client)
    t0 = 1_000_000.0
    jobs.update_job(redis_client, job_id, status="processing", started_at=t0)
    limit = settings.job_timeout_seconds + jobs.STALE_GRACE_SECONDS
    assert jobs.get_job(redis_client, job_id, settings, now=t0 + limit - 1)["status"] == "processing"
    stale = jobs.get_job(redis_client, job_id, settings, now=t0 + limit + 1)
    assert stale["status"] == "failed" and stale["error"] == jobs.STALE_ERROR
    # without settings (e.g. inside the worker) the raw status is returned
    assert jobs.get_job(redis_client, job_id, now=t0 + limit + 1)["status"] == "processing"


def test_stale_job_visible_through_api(make_client, settings, redis_client):
    client = make_client(run_inline=False)
    job_id = post(client).json()["job_id"]
    jobs.update_job(redis_client, job_id, status="processing", started_at=time.time() - 10 ** 6)
    body = client.get(f"/api/jobs/{job_id}").json()
    assert body["status"] == "failed" and body["error"] == jobs.STALE_ERROR


def _zip_bytes(entries: dict[str, bytes], compression=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


def _docx(extra: dict[str, bytes] | None = None) -> bytes:
    return _zip_bytes({"word/document.xml": b"<x/>", **(extra or {})})


def test_zip_bomb_by_total_size_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(formats, "MAX_UNCOMPRESSED_BYTES", 1000)
    p = tmp_path / "bomb.docx"
    p.write_bytes(_docx({"word/big.xml": b"0" * 5000}))
    with pytest.raises(formats.ArchiveRejected):
        formats.detect_format(p, "bomb.docx")


def test_zip_bomb_by_ratio_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(formats, "RATIO_FLOOR", 1000)
    p = tmp_path / "bomb.xlsx"
    p.write_bytes(_zip_bytes({"xl/workbook.xml": b"<x/>", "xl/sheet.xml": b"0" * 2_000_000}))
    with pytest.raises(formats.ArchiveRejected):
        formats.detect_format(p, "bomb.xlsx")


def test_normal_documents_pass_the_archive_check(tmp_path):
    p = tmp_path / "ok.docx"
    p.write_bytes(_docx({"word/styles.xml": b"<s>" + os.urandom(2000).hex().encode() + b"</s>"}))
    assert formats.detect_format(p, "ok.docx") == "docx"


def test_api_rejects_zip_bomb_with_friendly_error(make_client, monkeypatch):
    monkeypatch.setattr(formats, "MAX_UNCOMPRESSED_BYTES", 1000)
    r = post(make_client(), data=_docx({"word/big.xml": b"0" * 5000}), name="b.docx", target="pdf")
    assert r.status_code == 422 and "unreasonable size" in r.json()["detail"]


# ---------------- I5: capacity limits ----------------

def test_low_disk_space_gives_503(make_client, settings):
    settings.min_free_disk_mb = 10 ** 12
    r = post(make_client())
    assert r.status_code == 503 and r.json()["detail"].startswith("The service is busy")
    assert not any(settings.data_dir.iterdir())


def test_full_queue_gives_503(make_client, settings, redis_client):
    settings.max_queue_length = 2
    for i in range(2):
        redis_client.rpush("rq:queue:conversions", f"j{i}")
    r = post(make_client(run_inline=False))
    assert r.status_code == 503 and "busy" in r.json()["detail"]
    redis_client.lpop("rq:queue:conversions")
    assert post(make_client(run_inline=False)).status_code == 202


# ---------------- I6: blocked routes ----------------

@pytest.mark.parametrize("src,dst", [
    ("gif", "mp3"), ("gif", "wav"), ("gif", "flac"), ("png", "txt"), ("jpg", "txt"), ("svg", "txt"),
    ("gif", "txt"), ("mp4", "png"), ("mkv", "jpg"), ("mov", "webp"), ("mp4", "heic"),
])
def test_nonsensical_routes_are_not_offered(src, dst):
    assert dst not in registry.targets_for(src)
    assert registry.find_path(src, dst) is None
    with pytest.raises(ConversionError):
        pipeline.convert_file.__wrapped__(Path("x"), src, dst, Path("y"))


def test_blocked_routes_missing_from_api_and_rejected(make_client):
    body = make_client().get("/api/formats").json()
    assert "mp3" not in body["targets"]["gif"] and "txt" not in body["targets"]["png"]
    assert "gif" in body["targets"]["mp4"] and "mp3" in body["targets"]["mp4"]
    from tests.helpers import make_image
    r = post(make_client(), data=b"GIF89a" + b"\0" * 20, name="a.gif", target="mp3")
    assert r.status_code == 400


# ---------------- I8: previews and options ----------------

def test_formats_include_warnings_and_option_specs(make_client):
    body = make_client().get("/api/formats").json()
    assert any("lossy" in w for w in body["warnings"]["png"]["jpg"])
    assert all(w for dsts in body["warnings"].values() for w in dsts.values())
    opts = body["options"]
    assert opts["quality"] == {"type": "int", "min": 1, "max": 100, "targets": ["jpg", "webp", "heic"]}
    assert opts["bitrate"]["values"][0] == "64k" and opts["bitrate"]["targets"] == ["mp3"]
    assert set(opts) == set(__import__("app.main", fromlist=["OPTION_PARSERS"]).OPTION_PARSERS)


def test_preview_endpoint(make_client):
    c = make_client()
    r = c.get("/api/preview", params={"source": "png", "target": "jpeg"})
    assert r.status_code == 200 and r.json()["target_format"] == "jpg"
    assert r.json()["warnings"] == pipeline.preview_warnings("png", "jpg") and r.json()["warnings"]
    assert c.get("/api/preview", params={"source": "png", "target": "mp3"}).status_code == 400
    assert c.get("/api/preview", params={"source": "nope", "target": "mp3"}).status_code == 400


def test_bitrate_validated_against_the_ffmpeg_table(make_client):
    c = make_client()
    assert post(c, data=b"RIFF\0\0\0\0WAVE", name="a.wav", target="mp3", options={"bitrate": "999k"}).status_code == 400
    assert post(c, data=b"RIFF\0\0\0\0WAVE", name="a.wav", target="mp3", options={"bitrate": "10k"}).status_code == 400
    r = post(c, data=b"RIFF\0\0\0\0WAVE", name="a.wav", target="mp3", options={"bitrate": "192k"})
    assert r.status_code == 202


# ---------------- minor: headers, caps, size ----------------

def test_download_headers(make_client):
    c = make_client()
    job_id = post(c).json()["job_id"]
    h = c.get(f"/api/jobs/{job_id}/download").headers
    assert h["cache-control"] == "no-store" and h["content-security-policy"] == "sandbox"
    assert h["x-content-type-options"] == "nosniff" and h["content-disposition"].startswith("attachment")


def test_per_format_size_cap_is_checked_before_queueing(make_client, settings, redis_client, monkeypatch):
    from app.converters import documents
    monkeypatch.setattr(documents, "MAX_DOC_BYTES", 10)
    r = post(make_client(run_inline=False), data=b"# a heading that is longer than ten bytes\n", name="a.md", target="html")
    assert r.status_code == 413 and "at most" in r.json()["detail"]
    assert not any(settings.data_dir.iterdir()) and redis_client.keys("job:*") == []


def test_pipeline_does_not_recreate_a_swept_job_dir(tmp_path):
    src = tmp_path / "in.csv"
    src.write_text("a\n1\n")
    with pytest.raises(ConversionError, match="upload the file again"):
        pipeline.convert_file.__wrapped__(src, "csv", "json", tmp_path / "gone")
    assert not (tmp_path / "gone").exists()


def test_cleanup_interval_and_scandir_warning(tmp_path, monkeypatch, caplog):
    from app import cleanup
    assert cleanup.INTERVAL_SECONDS == 60

    def boom(_):
        raise PermissionError(13, "denied", "/very/secret/dir")

    monkeypatch.setattr(cleanup.os, "scandir", boom)
    with caplog.at_level("WARNING"):
        assert cleanup.purge_expired(tmp_path, 1) == 0
    assert "could not list" in caplog.text and "/very/secret" not in caplog.text


# ---------------- I9: csv -> json duplicate headers ----------------

def test_csv_json_duplicate_headers_are_renamed_with_warning(tmp_path):
    src = tmp_path / "in.csv"
    src.write_text("a,a,b,a\n1,2,3,4\n")
    r = pipeline.convert_file(src, "csv", "json", tmp_path / "o")
    assert json.loads(r.path.read_text()) == [{"a": "1", "a_2": "2", "b": "3", "a_3": "4"}]
    assert any("same name" in w for w in r.warnings)


def test_csv_json_rename_avoids_existing_names(tmp_path):
    src = tmp_path / "in.csv"
    src.write_text("a,a_2,a\n1,2,3\n")
    r = pipeline.convert_file(src, "csv", "json", tmp_path / "o")
    assert json.loads(r.path.read_text()) == [{"a": "1", "a_2": "2", "a_3": "3"}]


def test_csv_json_unique_headers_have_no_warning(tmp_path):
    src = tmp_path / "in.csv"
    src.write_text("a,b\n1,2\n")
    assert pipeline.convert_file(src, "csv", "json", tmp_path / "o").warnings == []


def test_csv_xlsx_write_only_keeps_text_cells(tmp_path):
    import openpyxl
    src = tmp_path / "in.csv"
    src.write_text("a,b\n=1+1,007\n")
    r = pipeline.convert_file(src, "csv", "xlsx", tmp_path / "o")
    ws = openpyxl.load_workbook(r.path).active
    assert [c.value for c in ws[2]] == ["=1+1", "007"] and all(c.data_type == "s" for c in ws[2])


# ---------------- warnings hygiene ----------------

def test_no_duplicate_lossy_or_colour_warnings_in_previews():
    for dst in ("mp3",):
        w = pipeline.preview_warnings("wav", dst)
        assert sum("lossy" in x for x in w) == 1
    w = pipeline.preview_warnings("mp4", "gif")
    assert sum("256" in x for x in w) == 1 and not any("colors" in x for x in w)
    mkv = pipeline.preview_warnings("mp4", "mkv")
    assert len(mkv) == 1 and "copied unchanged" in mkv[0]


def test_heic_is_marked_lossy():
    assert formats.FORMATS["heic"].lossy
    assert any("lossy" in w or "compressed" in w for w in pipeline.preview_warnings("png", "heic"))


def test_pandoc_two_stage_routes_warn_before_upload():
    for src, dst in [("md", "docx"), ("html", "epub"), ("epub", "docx"), ("docx", "epub"), ("odt", "epub"),
                     ("md", "odt"), ("epub", "odt")]:
        assert any("Pictures in the original" in w for w in pipeline.preview_warnings(src, dst)), (src, dst)
    for src, dst in [("md", "pdf"), ("html", "pdf"), ("epub", "pdf")]:
        assert any("Pictures in the original" in w for w in pipeline.preview_warnings(src, dst)), (src, dst)
    for src, dst in [("docx", "odt"), ("odt", "docx"), ("docx", "pdf"), ("md", "html")]:
        assert not any("Pictures in the original" in w for w in pipeline.preview_warnings(src, dst)), (src, dst)
