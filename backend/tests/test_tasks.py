from app import jobs, tasks
from app.errors import ConversionError


def make_job(settings, r, filename, src_fmt, dst_fmt, content, options=None):
    job_id, d = jobs.allocate(settings)
    (d / f"in.{src_fmt}").write_text(content, encoding="utf-8")
    jobs.create_job(r, settings, job_id, filename=filename, src_fmt=src_fmt, dst_fmt=dst_fmt,
                    options=options or {}, warnings=[])
    return job_id, d


def test_successful_job(settings, redis_client):
    job_id, d = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "done" and job["progress"] == 100 and job["output"] == "out.json"
    assert (d / "out.json").exists()
    assert not (d / "in.csv").exists()  # input removed as soon as the job finishes


def test_conversion_error_marks_job_failed_with_message(settings, redis_client):
    job_id, d = make_job(settings, redis_client, "t.json", "json", "csv", "{nope")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "failed" and "Invalid JSON" in job["error"]
    assert not (d / "in.json").exists()


def test_unexpected_error_hides_internals(settings, redis_client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret internal detail /srv/app/x.py")

    monkeypatch.setattr(tasks.pipeline, "convert_file", boom)
    job_id, d = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "failed"
    assert "secret" not in job["error"] and "unexpectedly" in job["error"]
    assert not (d / "in.csv").exists()


def test_unexpected_error_is_logged(settings, redis_client, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(tasks.pipeline, "convert_file", boom)
    job_id, _ = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    assert "secret internal detail" in caplog.text


def test_conversion_error_path_is_redacted(settings, redis_client, monkeypatch):
    def boom(*a, **k):
        raise ConversionError(f"bad file {settings.data_dir}/x/in.csv")

    monkeypatch.setattr(tasks.pipeline, "convert_file", boom)
    job_id, _ = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "failed" and str(settings.data_dir) not in job["error"]


def test_warnings_stored(settings, redis_client, monkeypatch):
    job_id, d = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    real = tasks.pipeline.convert_file

    def with_warning(*a, **k):
        res = real(*a, **k)
        res.warnings.append("heads up")
        return res

    monkeypatch.setattr(tasks.pipeline, "convert_file", with_warning)
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    assert "heads up" in jobs.get_job(redis_client, job_id)["warnings"]


def test_failure_to_record_status_does_not_raise(settings, redis_client, monkeypatch):
    job_id, d = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")

    def broken(*a, **k):
        raise ConnectionError("redis down")

    monkeypatch.setattr(tasks.jobs, "update_job", broken)
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)  # must not raise
    assert not (d / "in.csv").exists()


def test_missing_job_is_ignored(settings, redis_client):
    tasks.run_conversion("f" * 32, redis_client=redis_client, settings=settings)  # must not raise


def test_invalid_job_id_is_ignored(settings, redis_client):
    tasks.run_conversion("../evil", redis_client=redis_client, settings=settings)  # must not raise
    tasks.run_conversion("a" * 32 + "\n", redis_client=redis_client, settings=settings)


def test_progress_is_clamped_to_5_95(settings, redis_client, monkeypatch):
    seen = []
    real = tasks.jobs.update_job

    def spy(r, job_id, **fields):
        if "progress" in fields and "status" not in fields:
            seen.append(fields["progress"])
        return real(r, job_id, **fields)

    def fake(src, sf, df, d, opts, on_progress=None):
        for p in (0, 50, 100, 250, -5):
            on_progress(p)
        (d / "out.json").write_text("[]")
        return tasks.pipeline.ConversionResult(d / "out.json", [])

    monkeypatch.setattr(tasks.jobs, "update_job", spy)
    monkeypatch.setattr(tasks.pipeline, "convert_file", fake)
    job_id, _ = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    assert seen == [5, 50, 95, 95, 5]


def test_finished_job_is_not_rerun(settings, redis_client, monkeypatch):
    job_id, d = make_job(settings, redis_client, "t.csv", "csv", "json", "a\n1\n")
    jobs.update_job(redis_client, job_id, status="done", progress=100, output="out.json")

    def boom(*a, **k):
        raise AssertionError("must not run")

    monkeypatch.setattr(tasks.pipeline, "convert_file", boom)
    tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)
    job = jobs.get_job(redis_client, job_id)
    assert job["status"] == "done" and job["output"] == "out.json"
