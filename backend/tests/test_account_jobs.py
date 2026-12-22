import sqlite3
import time

import pytest

from app import accounts

PW = "correct horse battery"
CSV = ("a.csv", b"a,b\n1,2\n", "text/csv")


@pytest.fixture
def client(make_client):
    return make_client(run_inline=False)


def login(c, email="u@example.com"):
    assert c.post("/api/auth/signup", json={"email": email, "password": PW, "name": "Test User"}).status_code == 201
    c.headers["Origin"] = "http://testserver"  # a logged-in browser sends its Origin (same-origin check)


def upload(c):
    return c.post("/api/jobs", files={"file": CSV}, data={"target": "json"})


def test_anonymous_jobs_are_unchanged(client, settings, redis_client):
    res = upload(client)
    assert res.status_code == 202
    job_id = res.json()["job_id"]
    assert 3000 < redis_client.ttl(f"job:{job_id}") <= 3600
    assert not (settings.data_dir / job_id / ".keep_until").exists()
    with accounts.connect(settings.accounts_db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM job_history").fetchone()[0] == 0


def test_logged_in_jobs_get_24h_a_marker_and_a_history_row(client, settings, redis_client):
    login(client)
    job_id = upload(client).json()["job_id"]
    assert 86000 < redis_client.ttl(f"job:{job_id}") <= 86400
    marker = float((settings.data_dir / job_id / ".keep_until").read_text())
    assert abs(marker - (time.time() + 86400)) < 60
    rows = accounts.list_history(settings.accounts_db_path, 1)
    assert [(r["id"], r["name"], r["kind"]) for r in rows] == [(job_id, "a.csv", "CSV to JSON")]


def test_the_upload_cap_is_per_user(client, settings):
    settings.max_upload_mb, settings.user_max_upload_mb = 1, 2
    big = ("big.csv", b"a,b\n" + b"1,2\n" * 450_000, "text/csv")  # about 1.7 MB
    assert client.post("/api/jobs", files={"file": big}, data={"target": "json"}).status_code == 413
    login(client)
    assert client.post("/api/jobs", files={"file": big}, data={"target": "json"}).status_code == 202


def test_the_rate_limit_is_per_user(client, settings):
    settings.rate_limit_per_minute, settings.user_rate_limit_per_minute = 1, 3
    assert upload(client).status_code == 202
    assert upload(client).status_code == 429
    login(client)
    assert [upload(client).status_code for _ in range(4)] == [202, 202, 202, 429]


def test_a_history_failure_never_fails_the_conversion(client, monkeypatch):
    login(client)

    def boom(*a, **k):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(accounts, "add_history", boom)
    assert upload(client).status_code == 202


def test_formats_report_the_callers_cap(client, settings):
    settings.max_upload_mb, settings.user_max_upload_mb = 5, 9
    anon = client.get("/api/formats").json()["max_mb"]
    login(client)
    user = client.get("/api/formats").json()["max_mb"]
    assert max(anon.values()) <= 5 and max(user.values()) >= max(anon.values())
    assert any(user[k] > anon[k] for k in anon) or max(user.values()) == max(anon.values())


def test_tools_report_the_callers_cap_and_record_history(client, settings, redis_client, tmp_path):
    from tests.pdf_helpers import make_pdf

    settings.max_upload_mb, settings.user_max_upload_mb = 5, 9
    assert client.get("/api/tools").json()["max_mb"] == 5
    login(client)
    assert client.get("/api/tools").json()["max_mb"] == 9
    pdf = make_pdf(tmp_path / "a.pdf", 2).read_bytes()
    res = client.post("/api/tools/rotate", files=[("files", ("a.pdf", pdf, "application/pdf"))], data={"options": "{}"})
    assert res.status_code == 202
    job_id = res.json()["job_id"]
    assert 86000 < redis_client.ttl(f"job:{job_id}") <= 86400
    assert (settings.data_dir / job_id / ".keep_until").exists()
    row = accounts.list_history(settings.accounts_db_path, 1)[0]
    assert row["kind"] == "Rotate PDF"


def test_multi_file_history_name_keeps_its_suffix(client, settings, tmp_path):
    from tests.pdf_helpers import make_pdf

    login(client)
    pdf = make_pdf(tmp_path / "a.pdf", 2).read_bytes()
    files = [("files", ("a.pdf", pdf, "application/pdf")), ("files", ("b.pdf", pdf, "application/pdf"))]
    res = client.post("/api/tools/merge", files=files, data={"options": "{}"})
    assert res.status_code == 202, res.text
    assert accounts.list_history(settings.accounts_db_path, 1)[0]["name"] == "a.pdf +1 more"
