import logging
import smtplib
import sqlite3

import pytest

from app import accounts, mailer

OK = {"Origin": "http://testserver"}
EMAIL, PW, NEW_PW = "zana@example.com", "correct horse battery", "a brand new passphrase"
BAD_RESET = {"detail": "This reset link is invalid or has expired. Ask for a new one."}


@pytest.fixture
def client(make_client):
    return make_client(run_inline=False)


@pytest.fixture
def sent(monkeypatch):
    """(user_id, email, token) for every reset link the app tried to send."""
    calls = []
    monkeypatch.setattr(mailer, "send_password_reset", lambda settings, user_id, to, token: calls.append((user_id, to, token)))
    return calls


def signup(c):
    res = c.post("/api/auth/signup", json={"email": EMAIL, "password": PW, "name": "Test User"})
    assert res.status_code == 201
    session = c.cookies.get("cv_session")
    c.cookies.clear()
    return session


def forgot(c, email=EMAIL):
    return c.post("/api/auth/forgot", json={"email": email})


def reset(c, token, password=NEW_PW):
    return c.post("/api/auth/reset", json={"token": token, "password": password})


def login(c, password):
    c.cookies.clear()
    return c.post("/api/auth/login", json={"email": EMAIL, "password": password})


def rows(settings):
    conn = sqlite3.connect(settings.accounts_db_path)
    try:
        return conn.execute("SELECT token_hash, user_id, expires_at FROM password_resets").fetchall()
    finally:
        conn.close()


def test_forgot_answers_the_same_for_known_unknown_and_nonsense_emails(client, sent):
    signup(client)
    answers = [forgot(client, e) for e in (EMAIL, "ghost@example.com", "not an email", "x" * 400, "")]
    assert {(a.status_code, a.content) for a in answers} == {(202, b'{"ok":true}')}
    assert [to for _, to, _ in sent] == [EMAIL]


def test_only_a_hash_of_the_token_is_stored(client, settings, sent):
    signup(client)
    forgot(client, "  ZANA@Example.com ")
    [(token_hash, user_id, _)] = rows(settings)
    token = sent[0][2]
    assert token_hash == accounts._token_hash(token) != token
    assert user_id == sent[0][0]


def test_reset_changes_the_password_logs_in_and_ends_old_sessions(client, settings, sent):
    old_session = signup(client)
    forgot(client)
    res = reset(client, sent[0][2])
    assert res.status_code == 200
    assert res.json()["user"] == {"id": sent[0][0], "email": EMAIL, "name": "Test User"}
    cookie = res.headers["set-cookie"].lower()
    assert "cv_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert client.get("/api/auth/me").json()["user"]["email"] == EMAIL
    assert accounts.user_for_token(settings.accounts_db_path, old_session) is None
    assert rows(settings) == []
    assert login(client, PW).status_code == 401
    assert login(client, NEW_PW).status_code == 200


def test_a_token_works_once(client, sent):
    signup(client)
    forgot(client)
    assert reset(client, sent[0][2]).status_code == 200
    client.cookies.clear()
    again = reset(client, sent[0][2], "yet another password")
    assert again.status_code == 400 and again.json() == BAD_RESET
    assert login(client, NEW_PW).status_code == 200


@pytest.mark.parametrize("token", ["", "made-up", "x" * 500])
def test_unknown_tokens_are_rejected(client, token):
    res = reset(client, token)
    assert res.status_code == 400 and res.json() == BAD_RESET


def test_an_expired_token_is_rejected_and_later_purged(client, settings, sent):
    signup(client)
    settings.reset_ttl_seconds = -1
    forgot(client)
    res = reset(client, sent[0][2])
    assert res.status_code == 400 and res.json() == BAD_RESET
    assert login(client, PW).status_code == 200
    other = accounts.create_user(settings.accounts_db_path, "other@example.com", "x")
    accounts.create_reset_token(settings.accounts_db_path, other.id, 60)
    assert [r[1] for r in rows(settings)] == [other.id]


def test_a_weak_password_is_refused_and_the_token_survives(client, sent):
    signup(client)
    forgot(client)
    for bad in ["short", "x" * 129]:
        res = reset(client, sent[0][2], bad)
        assert res.status_code == 400 and res.json() == {"detail": "Use a password of 8 to 128 characters."}
    assert reset(client, sent[0][2]).status_code == 200


def test_a_newer_token_replaces_the_older_one(client, sent):
    signup(client)
    forgot(client)
    forgot(client)
    assert reset(client, sent[0][2]).status_code == 400
    assert reset(client, sent[1][2]).status_code == 200


def test_reset_lifts_the_login_lock(client, sent):
    signup(client)
    for _ in range(5):
        login(client, "bad bad bad")
    assert login(client, PW).status_code == 429
    assert forgot(client).status_code == 202
    assert reset(client, sent[0][2]).status_code == 200
    assert login(client, NEW_PW).status_code == 200


class FakeSMTP:
    log: list = []

    def __init__(self, host, port, **kwargs):
        self.log.append(("connect", host, port))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context):
        self.log.append(("starttls",))

    def login(self, user, password):
        self.log.append(("login", user, password))

    def send_message(self, msg, to_addrs):
        self.log.append(("send", msg, to_addrs))


@pytest.fixture
def smtp(monkeypatch, settings):
    FakeSMTP.log = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    settings.smtp_host = "smtp.example.com"
    settings.smtp_user = "resend"
    settings.smtp_password = "api-key"
    settings.smtp_from = "no-reply@convert.example.com"
    settings.public_url = "https://convert.example.com/"
    return FakeSMTP.log


def test_the_email_carries_a_link_to_the_public_url_not_the_request_host(client, smtp):
    signup(client)
    res = client.post("/api/auth/forgot", json={"email": EMAIL}, headers={"Host": "evil.example"})
    assert res.status_code == 202
    assert smtp[:3] == [("connect", "smtp.example.com", 587), ("starttls",), ("login", "resend", "api-key")]
    _, msg, to = smtp[3]
    assert to == [EMAIL] and msg["To"] == EMAIL and msg["From"] == "no-reply@convert.example.com"
    assert msg["Subject"] == "Reset your Convertly password"
    body = msg.get_content()
    assert "works for 30 minutes and can be used once" in body and "evil" not in body
    token = body.split("https://convert.example.com/#/reset/")[1].split()[0]
    assert reset(client, token).status_code == 200


@pytest.mark.parametrize("unset", ["smtp_host", "public_url"])
def test_without_mail_settings_the_link_is_only_logged(client, settings, smtp, caplog, unset):
    signup(client)
    setattr(settings, unset, "")
    with caplog.at_level(logging.WARNING, logger="app.mailer"):
        assert forgot(client).status_code == 202
    assert smtp == []
    base = "http://localhost" if unset == "public_url" else "https://convert.example.com"
    assert f"{base}/#/reset/" in caplog.text and EMAIL not in caplog.text
    token = caplog.text.split("/#/reset/")[1].split()[0]
    assert reset(client, token).status_code == 200


def test_an_smtp_failure_stays_on_the_server_and_is_logged_without_details(client, smtp, monkeypatch, caplog):
    def refuse(self, msg, to_addrs):
        raise smtplib.SMTPRecipientsRefused({EMAIL: (550, b"no")})

    monkeypatch.setattr(FakeSMTP, "send_message", refuse)
    signup(client)
    with caplog.at_level(logging.WARNING, logger="app.mailer"):
        res = forgot(client)
    assert res.status_code == 202 and res.json() == {"ok": True}
    assert "SMTPRecipientsRefused" in caplog.text
    assert EMAIL not in caplog.text and "api-key" not in caplog.text and "/#/reset/" not in caplog.text


@pytest.mark.parametrize("path,body", [("forgot", {"email": EMAIL}), ("reset", {"token": "x", "password": NEW_PW})])
def test_per_ip_rate_limit(client, settings, path, body):
    settings.auth_attempts_per_hour = 3
    answers = [client.post(f"/api/auth/{path}", json=body) for _ in range(4)]
    assert [a.status_code for a in answers][3] == 429 and 429 not in [a.status_code for a in answers][:3]
    assert answers[3].json() == {"detail": "Too many attempts. Try again later."}


def test_per_email_rate_limit_is_the_same_for_unknown_addresses(client, settings, redis_client, sent):
    settings.auth_attempts_per_hour = 3
    codes = []
    for _ in range(4):
        for key in redis_client.scan_iter("auth:ip:*"):  # as if each request came from a new IP
            redis_client.delete(key)
        codes.append(forgot(client, "ghost@example.com").status_code)
    assert codes == [202, 202, 202, 429]


@pytest.mark.parametrize("path,body", [("forgot", {"email": EMAIL}), ("reset", {"token": "x", "password": NEW_PW})])
def test_cross_site_requests_with_the_cookie_are_blocked(client, sent, path, body):
    signup(client)
    client.cookies.set("cv_session", "anything")
    assert client.post(f"/api/auth/{path}", json=body, headers={"Origin": "http://evil.example"}).status_code == 403
    assert sent == []
    assert client.post(f"/api/auth/{path}", json=body, headers=OK).status_code != 403
