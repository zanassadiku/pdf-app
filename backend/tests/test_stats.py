from app import jobs, stats, tasks
from app.errors import ConversionError


def make_job(settings, r, content="a\n1\n"):
    job_id, d = jobs.allocate(settings)
    (d / "in.csv").write_bytes(content.encode())
    jobs.create_job(r, settings, job_id, filename="t.csv", src_fmt="csv", dst_fmt="json", options={}, warnings=[])
    return job_id


def test_read_before_any_job_is_zero(settings):
    assert stats.read(settings.stats_db_path) == {"files": 0, "bytes": 0, "since": None}


def test_record_adds_up_and_keeps_the_start_date(settings):
    stats.record(settings.stats_db_path, 1, 100)
    first = stats.read(settings.stats_db_path)
    stats.record(settings.stats_db_path, 3, 50)
    second = stats.read(settings.stats_db_path)
    assert (second["files"], second["bytes"]) == (4, 150)
    assert first["since"] is not None and second["since"] == first["since"]


def test_record_never_raises(tmp_path):
    stats.record(tmp_path / "missing-dir" / "stats.db", 1, 1)  # cannot open: logged, not raised


def test_successful_conversion_is_counted_with_its_input_size(settings, redis_client):
    content = "a,b\n1,2\n"
    tasks.run_conversion(make_job(settings, redis_client, content), redis_client=redis_client, settings=settings)
    assert stats.read(settings.stats_db_path)["files"] == 1
    assert stats.read(settings.stats_db_path)["bytes"] == len(content.encode())


def test_every_upload_is_counted_even_if_the_conversion_fails(settings, redis_client, monkeypatch):
    def fail(*a, **k):
        raise ConversionError("nope")

    monkeypatch.setattr(tasks.pipeline, "convert_file", fail)
    tasks.run_conversion(make_job(settings, redis_client), redis_client=redis_client, settings=settings)
    assert stats.read(settings.stats_db_path)["files"] == 1


def test_stats_endpoint(make_client, settings):
    client = make_client()
    assert client.get("/api/stats").json() == {"files": 0, "bytes": 0, "since": None}
    stats.record(settings.stats_db_path, 2, 2048)
    res = client.get("/api/stats")
    assert res.status_code == 200
    body = res.json()
    assert (body["files"], body["bytes"]) == (2, 2048) and isinstance(body["since"], float)
    assert "max-age" in res.headers["cache-control"]
