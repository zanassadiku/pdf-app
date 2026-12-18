import logging
import time

import pytest

from app import jobs


def _make(settings, r, **kw):
    job_id, _ = jobs.allocate(settings)
    args = dict(filename="a.csv", src_fmt="csv", dst_fmt="json", options={}, warnings=[])
    args.update(kw)
    jobs.create_job(r, settings, job_id, **args)
    return job_id


def test_allocate_creates_dir_and_marker(settings):
    job_id, d = jobs.allocate(settings)
    assert jobs.JOB_ID_RE.match(job_id)
    assert d == jobs.job_dir(settings, job_id)
    assert (d / ".created").exists()


@pytest.mark.parametrize("bad", ["../etc", "a" * 31, "A" * 32, "a" * 32 + "\n", "", "..", "a" * 31 + "/", None])
def test_job_dir_rejects_bad_ids(settings, bad):
    with pytest.raises(ValueError):
        jobs.job_dir(settings, bad)


def test_job_dir_rejects_escape_via_symlink(settings, tmp_path):
    settings.data_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = settings.data_dir / ("b" * 32)
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError):
        jobs.job_dir(settings, "b" * 32)


def test_create_then_get_job(settings, redis_client):
    job_id = _make(settings, redis_client, filename="My Photo.PNG", src_fmt="png", dst_fmt="jpg",
                   options={"quality": 80}, warnings=["lossy"])
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "queued" and job["progress"] == 0
    assert job["src_fmt"] == "png" and job["dst_fmt"] == "jpg"
    assert job["stem"] == "My Photo"
    assert job["options"] == {"quality": 80} and job["warnings"] == ["lossy"]
    assert "created_at" not in job
    assert redis_client.ttl(f"job:{job_id}") <= settings.job_ttl_seconds


def test_create_job_rejects_bad_id(settings, redis_client):
    with pytest.raises(ValueError):
        jobs.create_job(redis_client, settings, "../x", filename="a", src_fmt="a", dst_fmt="b",
                        options={}, warnings=[])


def test_create_job_rejects_oversized_options(settings, redis_client):
    job_id, _ = jobs.allocate(settings)
    with pytest.raises(ValueError, match="too large"):
        jobs.create_job(redis_client, settings, job_id, filename="a", src_fmt="a", dst_fmt="b",
                        options={"k": "x" * 10000}, warnings=[])
    assert jobs.get_job(redis_client, job_id) is None


def test_update_job_changes_fields(settings, redis_client):
    job_id = _make(settings, redis_client)
    jobs.update_job(redis_client, job_id, status="done", progress=100, warnings=["w"], output="out.json")
    job = jobs.get_job(redis_client, job_id)
    assert (job["status"], job["progress"], job["warnings"], job["output"]) == ("done", 100, ["w"], "out.json")


def test_update_does_not_resurrect_expired_job(redis_client):
    jobs.update_job(redis_client, "a" * 32, status="done")
    assert jobs.get_job(redis_client, "a" * 32) is None
    assert redis_client.exists("job:" + "a" * 32) == 0


def test_update_validation(settings, redis_client):
    job_id = _make(settings, redis_client)
    with pytest.raises(ValueError):
        jobs.update_job(redis_client, "../x", status="done")
    with pytest.raises(ValueError, match="unknown"):
        jobs.update_job(redis_client, job_id, created_at="0")
    with pytest.raises(ValueError, match="status"):
        jobs.update_job(redis_client, job_id, status="bogus")
    for bad in ["../x.json", "/etc/passwd", "a\\b", ".."]:
        with pytest.raises(ValueError, match="filename"):
            jobs.update_job(redis_client, job_id, output=bad)
    with pytest.raises(ValueError, match="too large"):
        jobs.update_job(redis_client, job_id, options={"k": "x" * 10000})
    jobs.update_job(redis_client, job_id)  # no fields: no-op


def test_update_clamps_progress_and_cleans_error(settings, redis_client):
    job_id = _make(settings, redis_client)
    jobs.update_job(redis_client, job_id, progress=500, error="bad\nthing\r" + "x" * 500)
    job = jobs.get_job(redis_client, job_id)
    assert job["progress"] == 100
    assert "\n" not in job["error"] and "\r" not in job["error"] and len(job["error"]) == 200
    jobs.update_job(redis_client, job_id, progress=-5)
    assert jobs.get_job(redis_client, job_id)["progress"] == 0


def test_warnings_bounded(settings, redis_client):
    job_id = _make(settings, redis_client, warnings=["w" * 1000] * 80)
    w = jobs.get_job(redis_client, job_id)["warnings"]
    assert len(w) == jobs.MAX_WARNINGS and all(len(x) == 200 for x in w)


def test_get_job_invalid_id_is_none(redis_client):
    assert jobs.get_job(redis_client, "../x") is None
    assert jobs.get_job(redis_client, None) is None


def test_get_job_enforces_ttl_marker(settings, redis_client):
    job_id = _make(settings, redis_client)
    redis_client.hset(f"job:{job_id}", "created_at", repr(time.time() - 7200))
    assert jobs.get_job(redis_client, job_id) is None
    assert jobs.get_job(redis_client, job_id, ttl_seconds=10**6) is not None


@pytest.mark.parametrize("field,value", [
    ("options", "{not json"),
    ("options", "[1]"),
    ("warnings", '{"a": 1}'),
    ("warnings", "garbage"),
    ("progress", "abc"),
    ("status", "weird"),
    ("created_at", "yesterday"),
])
def test_get_job_corrupt_entries_are_missing(settings, redis_client, caplog, field, value):
    job_id = _make(settings, redis_client)
    redis_client.hset(f"job:{job_id}", field, value)
    with caplog.at_level(logging.WARNING, logger="app.jobs"):
        assert jobs.get_job(redis_client, job_id) is None
    assert "corrupt" in caplog.text


def test_get_job_missing_field_is_missing(settings, redis_client, caplog):
    job_id = _make(settings, redis_client)
    redis_client.hdel(f"job:{job_id}", "created_at")
    with caplog.at_level(logging.WARNING, logger="app.jobs"):
        assert jobs.get_job(redis_client, job_id) is None
    assert "corrupt" in caplog.text


def test_get_job_unknown_key_is_missing(redis_client):
    assert jobs.get_job(redis_client, "c" * 32) is None


def test_safe_stem_strips_paths_and_odd_characters():
    assert jobs.safe_stem("../../etc/passwd.png") == "passwd"
    assert jobs.safe_stem("my report (final)!.docx") == "my report _final__"
    assert jobs.safe_stem("....") == "converted"
    assert len(jobs.safe_stem("x" * 500 + ".png")) == 100


def test_safe_stem_windows_paths_and_control_chars():
    assert jobs.safe_stem("C:\\Users\\bob\\doc.pdf") == "doc"
    assert jobs.safe_stem('a"b\r\nc\x00d.txt') == "a_b__c_d"
    assert jobs.safe_stem("") == "converted"


def test_download_name_is_safe():
    assert jobs.download_name("My Photo", "jpg") == "My Photo.jpg"
    assert jobs.download_name('a"\r\nb/../c', "jpg") == "c.jpg"
    assert jobs.download_name("x", "../evil") == "x.bin"
    assert jobs.download_name("..", "png") == "converted.png"
