import pytest

PW = "correct horse battery"
OK = {"Origin": "http://testserver"}
CSV = ("a.csv", b"a,b\n1,2\n", "text/csv")


@pytest.fixture
def client(make_client):
    return make_client(run_inline=True)


def signup(c, email):
    assert c.post("/api/auth/signup", json={"email": email, "password": PW, "name": "Test User"}).status_code == 201


def upload(c):
    # A logged-in POST must carry Origin (app-wide same-origin check on cookie-bearing requests).
    res = c.post("/api/jobs", files={"file": CSV}, data={"target": "json"}, headers=OK)
    assert res.status_code == 202
    return res.json()["job_id"]


def test_history_requires_login(client):
    assert client.get("/api/me/jobs").status_code == 401
    assert client.delete("/api/me/jobs/" + "a" * 32, headers=OK).status_code == 401


def test_history_lists_my_jobs_with_live_status(client):
    signup(client, "a@example.com")
    job_id = upload(client)
    jobs = client.get("/api/me/jobs").json()["jobs"]
    assert [(j["id"], j["name"], j["kind"], j["status"]) for j in jobs] == [(job_id, "a.csv", "CSV to JSON", "done")]


def test_an_expired_job_is_listed_as_expired(client, redis_client):
    signup(client, "a@example.com")
    job_id = upload(client)
    redis_client.delete(f"job:{job_id}")
    assert client.get("/api/me/jobs").json()["jobs"][0]["status"] == "expired"


def test_users_never_see_each_others_jobs(client):
    signup(client, "a@example.com")
    upload(client)
    client.post("/api/auth/logout", headers=OK)
    signup(client, "b@example.com")
    assert client.get("/api/me/jobs").json()["jobs"] == []


def test_delete_removes_files_redis_and_row(client, settings, redis_client):
    signup(client, "a@example.com")
    job_id = upload(client)
    assert client.delete(f"/api/me/jobs/{job_id}", headers=OK).status_code == 204
    assert not (settings.data_dir / job_id).exists()
    assert not redis_client.exists(f"job:{job_id}")
    assert client.get("/api/me/jobs").json()["jobs"] == []
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_deleting_someone_elses_job_is_404_and_changes_nothing(client, settings):
    signup(client, "a@example.com")
    job_id = upload(client)
    client.post("/api/auth/logout", headers=OK)
    signup(client, "b@example.com")
    assert client.delete(f"/api/me/jobs/{job_id}", headers=OK).status_code == 404
    assert (settings.data_dir / job_id).exists()


def test_a_bad_id_is_a_422_not_a_traversal(client):
    signup(client, "a@example.com")
    assert client.delete("/api/me/jobs/..%2F..%2Fetc", headers=OK).status_code in (404, 422)
