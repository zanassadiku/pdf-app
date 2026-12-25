import pytest


PW = "correct horse battery"
CSV = ("a.csv", b"a,b\n1,2\n", "text/csv")


@pytest.fixture
def client(make_client, settings):
    settings.guest_daily_limit = 3
    return make_client(run_inline=False)


def upload(c):
    return c.post("/api/jobs", files={"file": CSV}, data={"target": "json"})


def login(c):
    assert c.post("/api/auth/signup", json={"email": "q@example.com", "password": PW, "name": "Test User"}).status_code == 201
    c.headers["Origin"] = "http://testserver"


def test_guests_get_the_daily_limit_then_a_clear_refusal(client):
    assert client.get("/api/quota").json() == {"limit": 3, "used": 0, "remaining": 3}
    for _ in range(3):
        assert upload(client).status_code == 202
    assert client.get("/api/quota").json() == {"limit": 3, "used": 3, "remaining": 0}
    res = upload(client)
    assert res.status_code == 429
    assert "3 free conversions for today" in res.json()["detail"]
    assert "Log in" in res.json()["detail"]


def test_a_rejected_upload_costs_nothing(client):
    res = client.post("/api/jobs", files={"file": ("x.bin", b"\x00\x01garbage", "application/octet-stream")}, data={"target": "json"})
    assert res.status_code >= 400
    assert client.get("/api/quota").json()["used"] == 0


def test_logged_in_users_have_no_daily_limit(client):
    for _ in range(3):
        upload(client)
    assert upload(client).status_code == 429
    login(client)
    assert client.get("/api/quota").json()["limit"] is None
    for _ in range(5):
        assert upload(client).status_code == 202
