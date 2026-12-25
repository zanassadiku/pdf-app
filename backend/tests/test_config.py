from app.config import Settings


def test_defaults(monkeypatch):
    for name in ("MAX_UPLOAD_MB", "JOB_TTL_SECONDS", "TOOL_TIMEOUT_SECONDS", "RATE_LIMIT_PER_MINUTE"):
        monkeypatch.delenv(f"CONVERTER_{name}", raising=False)
    s = Settings()
    assert s.max_upload_mb == 200
    assert s.job_ttl_seconds == 3600
    assert s.tool_timeout_seconds == 300
    assert s.rate_limit_per_minute == 30


def test_env_override(monkeypatch):
    monkeypatch.setenv("CONVERTER_MAX_UPLOAD_MB", "5")
    assert Settings().max_upload_bytes == 5 * 1024 * 1024

def test_account_defaults():
    s = Settings()
    assert not hasattr(s, "user_max_upload_mb")  # accounts add a history only, no bigger limits
    assert s.cookie_secure == "auto" and s.session_days == 30
    assert (s.login_max_failures, s.login_lock_seconds, s.auth_attempts_per_hour) == (5, 900, 20)
