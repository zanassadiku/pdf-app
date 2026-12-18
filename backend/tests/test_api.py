import json


def post(client, data=b"a,b\n1,2\n", name="t.csv", target="json", options=None):
    form = {"target": target}
    if options is not None:
        form["options"] = json.dumps(options)
    return client.post("/api/jobs", files={"file": (name, data)}, data=form)


def test_health(make_client):
    assert make_client().get("/api/health").json() == {"status": "ok"}


def test_formats_lists_targets(make_client):
    body = make_client().get("/api/formats").json()
    assert body["formats"]["png"] == {"category": "image", "mime": "image/png", "lossy": False}
    assert "json" in body["targets"]["csv"] and "pdf" in body["targets"]["docx"]
    assert "csv" not in body["targets"]["csv"]


def test_full_flow_csv_to_json(make_client):
    client = make_client()
    r = post(client)
    assert r.status_code == 202
    body = r.json()
    assert body["source_format"] == "csv" and body["target_format"] == "json"
    job = client.get(f"/api/jobs/{body['job_id']}").json()
    assert job["status"] == "done" and job["progress"] == 100
    assert job["download_url"] == f"/api/jobs/{body['job_id']}/download"
    dl = client.get(job["download_url"])
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("application/json")
    assert 'filename="t.json"' in dl.headers["content-disposition"]
    assert json.loads(dl.content) == [{"a": "1", "b": "2"}]


def test_warnings_returned_at_creation(make_client):
    # png -> jpg is lossy and flattens transparency
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (4, 4), (255, 0, 0, 0)).save(buf, format="PNG")
    r = post(make_client(), data=buf.getvalue(), name="a.png", target="jpg")
    assert r.status_code == 202
    assert any("lossy" in w for w in r.json()["warnings"])


def test_unrecognised_file_is_415(make_client):
    r = post(make_client(), data=b"\xff\xfe\x00garbage", name="x.csv")
    assert r.status_code == 415


def test_unknown_target_is_400(make_client):
    assert post(make_client(), target="exe").status_code == 400


def test_unsupported_pair_is_400(make_client):
    r = post(make_client(), target="mp4")
    assert r.status_code == 400 and "convert" in r.json()["detail"]


def test_same_format_is_400(make_client):
    assert post(make_client(), target="csv").status_code == 400


def test_bad_options_is_400(make_client):
    client = make_client()
    form = {"target": "json", "options": "[1]"}
    r = client.post("/api/jobs", files={"file": ("t.csv", b"a\n1\n")}, data=form)
    assert r.status_code == 400


def test_too_large_is_413_and_nothing_left_on_disk(make_client, settings):
    big = b"a,b\n" + b"1,2\n" * (600 * 1024)  # > 1 MB limit from the fixture
    r = post(make_client(), data=big)
    assert r.status_code == 413
    assert list(settings.data_dir.iterdir()) == []


def test_conversion_failure_is_reported(make_client):
    client = make_client()
    job_id = post(client, data=b"{nope", name="t.json", target="csv").json()["job_id"]
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "failed" and "Invalid JSON" in job["error"]
    assert "download_url" not in job


def test_download_before_done_is_409_and_unknown_is_404(make_client):
    client = make_client(run_inline=False)
    job_id = post(client).json()["job_id"]
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "queued"
    assert client.get(f"/api/jobs/{job_id}/download").status_code == 409
    assert client.get(f"/api/jobs/{'0' * 32}").status_code == 404
    assert client.get(f"/api/jobs/{'0' * 32}/download").status_code == 404


def test_malformed_job_id_is_422(make_client):
    assert make_client().get("/api/jobs/not-an-id").status_code == 422


def test_events_stream_ends_with_final_state(make_client):
    client = make_client()
    job_id = post(client).json()["job_id"]
    r = client.get(f"/api/jobs/{job_id}/events")
    assert r.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["status"] == "done"


def test_rate_limit(make_client, settings):
    settings.rate_limit_per_minute = 2
    client = make_client()
    assert post(client).status_code == 202
    assert post(client).status_code == 202
    assert post(client).status_code == 429


def test_download_headers_are_attachment_and_nosniff(make_client):
    client = make_client()
    job_id = post(client, name="r\u00e9sum\u00e9 \u00fc.csv").json()["job_id"]
    dl = client.get(f"/api/jobs/{job_id}/download")
    cd = dl.headers["content-disposition"]
    assert cd.startswith("attachment;") and "filename*=UTF-8''" in cd
    assert "%C3%A9" in cd and "\n" not in cd
    assert dl.headers["x-content-type-options"] == "nosniff"


def test_download_header_never_inline_for_html_like_output(make_client):
    client = make_client()
    job_id = post(client, data=b"<a>1</a>", name='x".xml', target="json").json()["job_id"]
    dl = client.get(f"/api/jobs/{job_id}/download")
    assert dl.headers["content-disposition"].startswith("attachment;")
    assert dl.headers["content-disposition"].count('"') == 2


def test_download_410_when_file_deleted(make_client, settings, redis_client):
    client = make_client()
    job_id = post(client).json()["job_id"]
    from app import jobs

    out = settings.data_dir / job_id / jobs.get_job(redis_client, job_id)["output"]
    out.unlink()
    assert client.get(f"/api/jobs/{job_id}/download").status_code == 410


def test_options_allow_list_and_typing(make_client):
    client = make_client()
    assert post(client, options={"evil": 1}).status_code == 400
    assert post(client, options={"quality": {"a": 1}}).status_code == 400
    assert post(client, options={"quality": "abc"}).status_code == 400
    assert post(client, options={"quality": "80"}).status_code == 202


def test_errors_do_not_leak_paths(make_client, settings):
    client = make_client()
    r = post(client, data=b"\xff\xfe\x00garbage", name="x.csv")
    assert str(settings.data_dir) not in r.text


def test_events_unknown_job_is_gone(make_client):
    r = make_client().get(f"/api/jobs/{'0' * 32}/events")
    assert "event: gone" in r.text


def test_newline_id_is_not_found_or_invalid(make_client):
    r = make_client().get(f"/api/jobs/{'0' * 32}%0A")
    assert r.status_code in (404, 422)


def test_enqueue_failure_cleans_up(make_client, settings, redis_client):
    from app.deps import get_enqueue
    from app.main import app

    client = make_client()

    def boom(job_id):
        raise RuntimeError("redis down at /secret/path")

    app.dependency_overrides[get_enqueue] = lambda: boom
    r = post(client)
    assert r.status_code == 503 and "/secret" not in r.text
    assert list(settings.data_dir.iterdir()) == []
    assert redis_client.keys("job:*") == []


def test_events_stream_has_max_lifetime(make_client, settings, monkeypatch):
    settings.sse_max_seconds = 0
    client = make_client(run_inline=False)
    job_id = post(client).json()["job_id"]
    r = client.get(f"/api/jobs/{job_id}/events")
    assert "event: reconnect" in r.text


def test_huge_int_options_is_400(make_client):
    client = make_client()
    form = {"target": "json", "options": '{"quality": ' + "9" * 5000 + "}"}
    assert client.post("/api/jobs", files={"file": ("t.csv", b"a\n1\n")}, data=form).status_code == 400
    form["options"] = "[" + "9" * 4400 + "]"
    assert client.post("/api/jobs", files={"file": ("t.csv", b"a\n1\n")}, data=form).status_code == 400


def test_oversized_options_rejected_before_upload(make_client, settings):
    client = make_client()
    r = post(client, options={"bitrate": "1" * 5000})
    assert r.status_code == 400
    assert not settings.data_dir.exists() or list(settings.data_dir.iterdir()) == []


def test_string_int_options_are_strict(make_client):
    client = make_client()
    for bad in ("1_000", "\u0661\u0662", "-5", " ", "0", "101"):
        assert post(client, options={"quality": bad}).status_code == 400, bad
    assert post(client, options={"quality": "80"}).status_code == 202


def test_events_unchanged_status_yields_keepalive(make_client, settings, monkeypatch):
    import app.main as m

    monkeypatch.setattr(m, "SSE_POLL_SECONDS", 0.01)
    settings.sse_max_seconds = 1
    client = make_client(run_inline=False)
    job_id = post(client).json()["job_id"]
    r = client.get(f"/api/jobs/{job_id}/events")
    assert ": ping" in r.text and "event: reconnect" in r.text


def test_deeply_nested_options_under_size_limit_is_400(make_client):
    client = make_client()
    form = {"target": "json", "options": "[" * 3000}
    assert client.post("/api/jobs", files={"file": ("t.csv", b"a\n1\n")}, data=form).status_code == 400
    form["options"] = '{"quality": ' + "9" * 4000 + "}"
    assert client.post("/api/jobs", files={"file": ("t.csv", b"a\n1\n")}, data=form).status_code == 400


def test_formats_reports_size_limits(make_client):
    body = make_client().get("/api/formats").json()
    assert set(body["max_mb"]) == set(body["formats"])
    assert all(isinstance(v, int) and 0 <= v <= 200 for v in body["max_mb"].values())
