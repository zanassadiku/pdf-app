import pytest

from app import accounts

OK = {"Origin": "http://testserver"}
EMAIL, PW = "Zana@Example.com", "correct horse battery"


@pytest.fixture
def client(make_client):
    return make_client(run_inline=False)


def signup(c, email=EMAIL, pw=PW):
    return c.post("/api/auth/signup", json={"email": email, "password": pw, "name": "Test User"})


def test_signup_sets_a_hardened_cookie_and_returns_the_user(client):
    res = signup(client)
    assert res.status_code == 201
    assert res.json()["user"]["email"] == "zana@example.com"
    cookie = res.headers["set-cookie"].lower()
    assert "cv_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "secure" not in cookie  # auto + plain http
    assert "max-age=2592000" in cookie


def test_secure_flag_follows_the_setting(client, settings):
    settings.cookie_secure = "true"
    assert "secure" in signup(client).headers["set-cookie"].lower()


@pytest.mark.parametrize(
    "email,pw,status",
    [("not-an-email", PW, 422), ("a@b.co", "short", 422), ("a@b.co", "x" * 129, 422)],
)
def test_signup_validation(client, email, pw, status):
    assert signup(client, email, pw).status_code == status


def test_signup_duplicate_email_is_409(client):
    assert signup(client).status_code == 201
    client.cookies.clear()  # a logged-in browser would send its Origin; this test is about the duplicate
    assert signup(client, email="ZANA@example.com").status_code == 409


def test_me_when_logged_out_and_in(client):
    out = client.get("/api/auth/me").json()
    assert out["user"] is None and out["limits"]["retention_hours"] == 1
    signup(client)
    me = client.get("/api/auth/me").json()
    assert me["user"]["email"] == "zana@example.com"
    assert me["limits"] == {"max_upload_mb": 400, "retention_hours": 24, "rate_per_minute": 60}


def test_login_logout_roundtrip(client):
    signup(client)
    client.post("/api/auth/logout", headers=OK)
    assert client.get("/api/auth/me").json()["user"] is None
    res = client.post("/api/auth/login", json={"email": EMAIL, "password": PW})
    assert res.status_code == 200 and res.json()["user"]["email"] == "zana@example.com"
    assert client.get("/api/auth/me").json()["user"] is not None
    assert client.post("/api/auth/logout", headers=OK).status_code == 204
    assert client.get("/api/auth/me").json()["user"] is None


def test_wrong_password_and_unknown_email_get_their_own_messages(client):
    signup(client)
    client.cookies.clear()
    a = client.post("/api/auth/login", json={"email": EMAIL, "password": "nope nope nope"})
    b = client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "nope nope nope"})
    assert a.status_code == 401 and a.json() == {"detail": "Wrong email or password."}
    assert b.status_code == 404 and b.json() == {"detail": "There's no account with this email."}


def test_lockout_after_five_failures_even_for_the_right_password(client):
    signup(client)
    client.cookies.clear()
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": EMAIL, "password": "bad bad bad"}).status_code == 401
    locked = client.post("/api/auth/login", json={"email": EMAIL, "password": PW})
    assert locked.status_code == 429 and "Try again later" in locked.json()["detail"]


def test_unknown_emails_lock_the_same_way(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "bad bad bad"}).status_code == 404
    assert client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "bad bad bad"}).status_code == 429


def test_success_clears_the_failure_counter(client):
    signup(client)
    client.cookies.clear()
    for _ in range(4):
        client.post("/api/auth/login", json={"email": EMAIL, "password": "bad bad bad"})
    assert client.post("/api/auth/login", json={"email": EMAIL, "password": PW}).status_code == 200
    client.cookies.clear()  # the new session cookie would trigger the same-origin check
    for _ in range(4):
        assert client.post("/api/auth/login", json={"email": EMAIL, "password": "bad bad bad"}).status_code == 401


def test_per_ip_attempt_cap(client, settings):
    settings.auth_attempts_per_hour = 3
    codes = [client.post("/api/auth/login", json={"email": f"u{i}@example.com", "password": "bad bad bad"}).status_code for i in range(4)]
    assert codes == [404, 404, 404, 429]


def test_cross_site_requests_with_the_cookie_are_blocked(client):
    signup(client)
    assert client.post("/api/auth/logout").status_code == 403  # no Origin or Referer
    assert client.post("/api/auth/logout", headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post("/api/auth/logout", headers={"Referer": "http://testserver/x"}).status_code == 204


def test_requests_without_the_cookie_are_not_origin_checked(client):
    assert signup(client).status_code == 201  # no cookie yet, no Origin header: fine


def test_a_tampered_cookie_means_anonymous(client):
    signup(client)
    client.cookies.set("cv_session", "garbage")
    assert client.get("/api/auth/me").json()["user"] is None


def test_delete_account_needs_the_password_and_removes_everything(client, settings):
    signup(client)
    assert client.request("DELETE", "/api/auth/account", json={"password": "wrong wrong"}, headers=OK).status_code == 401
    assert client.request("DELETE", "/api/auth/account", json={"password": PW}, headers=OK).status_code == 204
    assert accounts.get_user_by_email(settings.accounts_db_path, "zana@example.com") is None
    assert client.get("/api/auth/me").json()["user"] is None


def test_delete_account_requires_login(client):
    assert client.request("DELETE", "/api/auth/account", json={"password": PW}, headers=OK).status_code == 401


def test_login_with_a_cookie_invalidates_the_old_session(client, settings):
    signup(client)
    old = client.cookies.get("cv_session")
    assert accounts.user_for_token(settings.accounts_db_path, old) is not None
    res = client.post("/api/auth/login", json={"email": EMAIL, "password": PW}, headers=OK)
    assert res.status_code == 200
    assert accounts.user_for_token(settings.accounts_db_path, old) is None
    assert accounts.user_for_token(settings.accounts_db_path, client.cookies.get("cv_session")) is not None


def test_signup_with_a_cookie_invalidates_the_old_session(client, settings):
    signup(client)
    old = client.cookies.get("cv_session")
    res = client.post("/api/auth/signup", json={"email": "other@example.com", "password": PW, "name": "Test User"}, headers=OK)
    assert res.status_code == 201
    assert accounts.user_for_token(settings.accounts_db_path, old) is None


def test_login_answers_429_instead_of_hanging_when_hashing_is_saturated(client, monkeypatch):
    signup(client)
    client.cookies.clear()
    monkeypatch.setattr(accounts, "SCRYPT_WAIT_SECONDS", 0.05)
    held = [accounts.SCRYPT_SLOTS.acquire() for _ in range(2)]
    try:
        res = client.post("/api/auth/login", json={"email": EMAIL, "password": PW})
        assert res.status_code == 429 and res.json()["detail"] == "Too many attempts. Try again later."
        assert client.post("/api/auth/signup", json={"email": "n@example.com", "password": PW, "name": "Test User"}).status_code == 429
        res = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": PW})  # dummy-hash path
        assert res.status_code == 429
    finally:
        for _ in held:
            accounts.SCRYPT_SLOTS.release()
    assert client.post("/api/auth/login", json={"email": EMAIL, "password": PW}).status_code == 200


def test_signup_needs_a_name_and_returns_it_tidied(client):
    no_name = client.post("/api/auth/signup", json={"email": EMAIL, "password": PW})
    assert no_name.status_code == 422 and no_name.json()["detail"] == "Enter your name (up to 60 characters)."
    for bad in ["   ", "x" * 61, "Bad\u0000Name", "Zero\u200bWidth"]:
        assert client.post("/api/auth/signup", json={"email": EMAIL, "password": PW, "name": bad}).status_code == 422
    res = client.post("/api/auth/signup", json={"email": EMAIL, "password": PW, "name": "  Zana   Sadiku "})
    assert res.status_code == 201
    assert res.json()["user"]["name"] == "Zana Sadiku"
    assert client.get("/api/auth/me").json()["user"]["name"] == "Zana Sadiku"


def test_the_name_can_be_changed(client):
    signup(client)
    client.headers["Origin"] = "http://testserver"
    res = client.patch("/api/auth/account", json={"name": "New Name"})
    assert res.status_code == 200 and res.json()["user"]["name"] == "New Name"
    assert client.get("/api/auth/me").json()["user"]["name"] == "New Name"
    assert client.patch("/api/auth/account", json={"name": ""}).status_code == 422
    client.cookies.clear()
    assert client.patch("/api/auth/account", json={"name": "Someone"}).status_code == 401


def test_accounts_made_before_names_get_an_empty_name(settings):
    import sqlite3

    settings.accounts_db_path.parent.mkdir(parents=True, exist_ok=True)
    old = sqlite3.connect(settings.accounts_db_path)
    old.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at REAL NOT NULL)")
    old.execute("INSERT INTO users (email, password_hash, created_at) VALUES ('old@example.com', 'x', 0)")
    old.commit()
    old.close()
    user = accounts.get_user_by_email(settings.accounts_db_path, "old@example.com")
    assert user is not None and user.name == ""
