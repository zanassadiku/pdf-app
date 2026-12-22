import time

import pytest

from app import accounts


@pytest.fixture
def db(settings):
    return settings.accounts_db_path


def test_hash_roundtrip_and_wrong_password():
    stored = accounts.hash_password("correct horse")
    assert stored.startswith("scrypt$")
    assert accounts.verify_password("correct horse", stored)
    assert not accounts.verify_password("wrong horse", stored)


def test_hashes_are_salted():
    assert accounts.hash_password("same") != accounts.hash_password("same")


@pytest.mark.parametrize("bad", ["", "nonsense", "scrypt$x$y", "scrypt$16$8$1$!!$!!", "md5$1$2$3$4$5"])
def test_verify_rejects_malformed_hashes(bad):
    assert accounts.verify_password("whatever", bad) is False


def test_dummy_hash_never_matches_a_real_password():
    assert accounts.verify_password("anything", accounts.dummy_hash()) is False


@pytest.mark.parametrize(
    "raw,expected",
    [(" A@B.com ", "a@b.com"), ("user@example.org", "user@example.org"), ("nope", None), ("a@b@c", None),
     ("a b@c.d", None), ("@x.y", None), ("x@", None), ("a" * 250 + "@b.co", None), (None, None), (5, None)],
)
def test_normalize_email(raw, expected):
    assert accounts.normalize_email(raw) == expected


@pytest.mark.parametrize("pw,ok", [("12345678", True), ("1234567", False), ("x" * 128, True), ("x" * 129, False), (None, False)])
def test_password_rules(pw, ok):
    assert accounts.password_ok(pw) is ok


def test_create_user_and_unique_email(db):
    u = accounts.create_user(db, "a@b.co", accounts.hash_password("password1"))
    assert u is not None and u.email == "a@b.co"
    assert accounts.create_user(db, "a@b.co", "x") is None
    assert accounts.get_user_by_email(db, "a@b.co").id == u.id
    assert accounts.get_user_by_email(db, "nobody@b.co") is None


def test_session_roundtrip_tamper_expiry_and_delete(db):
    u = accounts.create_user(db, "a@b.co", "h")
    token = accounts.create_session(db, u.id, 3600)
    assert accounts.user_for_token(db, token).id == u.id
    assert accounts.user_for_token(db, token + "x") is None
    assert accounts.user_for_token(db, "") is None
    stale = accounts.create_session(db, u.id, -1)
    assert accounts.user_for_token(db, stale) is None
    assert accounts.purge_sessions(db) == 1
    accounts.delete_session(db, token)
    assert accounts.user_for_token(db, token) is None


def test_tokens_are_stored_hashed(db):
    u = accounts.create_user(db, "a@b.co", "h")
    token = accounts.create_session(db, u.id, 3600)
    with accounts.connect(db) as conn:
        stored = [row[0] for row in conn.execute("SELECT token_hash FROM sessions")]
    assert token not in stored and len(stored[0]) == 64


def test_delete_user_removes_sessions_and_history(db):
    u = accounts.create_user(db, "a@b.co", "h")
    token = accounts.create_session(db, u.id, 3600)
    accounts.add_history(db, u.id, "a" * 32, "f.csv", "CSV to JSON", time.time(), time.time() + 60)
    accounts.delete_user(db, u.id)
    assert accounts.user_for_token(db, token) is None
    assert accounts.get_user_by_email(db, "a@b.co") is None
    with accounts.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM job_history").fetchone()[0] == 0


def test_history_is_per_user_newest_first_and_deletable_only_by_owner(db):
    a = accounts.create_user(db, "a@b.co", "h")
    b = accounts.create_user(db, "b@b.co", "h")
    now = time.time()
    accounts.add_history(db, a.id, "1" * 32, "old.csv", "CSV to JSON", now - 50, now + 100)
    accounts.add_history(db, a.id, "2" * 32, "new.csv", "CSV to JSON", now - 5, now + 100)
    accounts.add_history(db, b.id, "3" * 32, "other.csv", "CSV to JSON", now, now + 100)
    assert [j["id"] for j in accounts.list_history(db, a.id)] == ["2" * 32, "1" * 32]
    assert [j["id"] for j in accounts.list_history(db, b.id)] == ["3" * 32]
    assert accounts.delete_history(db, b.id, "1" * 32) is False
    assert accounts.delete_history(db, a.id, "1" * 32) is True
    assert [j["id"] for j in accounts.list_history(db, a.id)] == ["2" * 32]


def test_list_history_keeps_30_days(db):
    a = accounts.create_user(db, "a@b.co", "h")
    now = time.time()
    accounts.add_history(db, a.id, "1" * 32, "gone.csv", "k", now - 32 * 86400, now - 31 * 86400)
    accounts.add_history(db, a.id, "2" * 32, "recent.csv", "k", now - 20 * 86400, now - 19 * 86400)
    ids = [j["id"] for j in accounts.list_history(db, a.id)]
    assert ids == ["2" * 32]  # rows from the last 30 days stay (shown as expired); older ones are pruned
