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


def test_logged_in_jobs_keep_the_same_hour_and_get_a_history_row(client, settings, redis_client):
    login(client)
    job_id = upload(client).json()["job_id"]
    assert 3000 < redis_client.ttl(f"job:{job_id}") <= 3600
    assert not (settings.data_dir / job_id / ".keep_until").exists()
    rows = accounts.list_history(settings.accounts_db_path, 1)
    assert [(r["id"], r["name"], r["kind"]) for r in rows] == [(job_id, "a.csv", "CSV to JSON")]


def test_the_upload_cap_is_the_same_when_logged_in(client, settings):
    settings.max_upload_mb = 1
    big = ("big.csv", b"a,b\n" + b"1,2\n" * 450_000, "text/csv")  # about 1.7 MB
    assert client.post("/api/jobs", files={"file": big}, data={"target": "json"}).status_code == 413
    login(client)
    assert client.post("/api/jobs", files={"file": big}, data={"target": "json"}).status_code == 413


def test_the_rate_limit_is_the_same_but_counted_per_account(client, settings):
    settings.rate_limit_per_minute = 2
    assert [upload(client).status_code for _ in range(3)] == [202, 202, 429]
    login(client)
    assert [upload(client).status_code for _ in range(3)] == [202, 202, 429]


def test_a_history_failure_never_fails_the_conversion(client, monkeypatch):
    login(client)

    def boom(*a, **k):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(accounts, "add_history", boom)
    assert upload(client).status_code == 202


def test_formats_report_the_same_cap_logged_in(client, settings):
    settings.max_upload_mb = 5
    anon = client.get("/api/formats").json()["max_mb"]
    login(client)
    assert client.get("/api/formats").json()["max_mb"] == anon and max(anon.values()) <= 5
