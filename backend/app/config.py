from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CONVERTER_")

    redis_url: str = "redis://localhost:6379/0"
    data_dir: Path = Path("/data")
    max_upload_mb: int = 200
    job_ttl_seconds: int = 3600
    tool_timeout_seconds: int = 300
    rate_limit_per_minute: int = 30
    sse_max_seconds: int = 300
    redis_timeout_seconds: float = 5.0
    min_free_disk_mb: int = 1024
    max_queue_length: int = 200
    stats_db_path: Path = Path("/stats/stats.db")  # site-wide totals for the home page
    # Output formats the site offers (comma-separated), so each file shows a short list. Empty = every route.
    # Any known format is still accepted as an input.
    output_formats: str = "pdf,docx,txt,jpg,png,webp,mp3,wav,mp4,xlsx,csv"

    # --- optional accounts ---
    accounts_db_path: Path = Path("/accounts/accounts.db")
    cookie_secure: str = "auto"  # "auto" (secure iff the request is https), "true" or "false"
    session_days: int = 30
    login_max_failures: int = 5
    login_lock_seconds: int = 900
    auth_attempts_per_hour: int = 20

    # --- password reset by email (sent only when both smtp_host and public_url are set) ---
    public_url: str = ""  # the site's own address, used in emailed links
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_security: str = "starttls"  # "starttls", "ssl" or "none"
    reset_ttl_seconds: int = 1800

    @property
    def offered_outputs(self) -> frozenset[str] | None:
        """The allowed output formats, or None when every route is offered."""
        ids = frozenset(x.strip().lower() for x in self.output_formats.split(",") if x.strip())
        return ids or None

    @property
    def job_timeout_seconds(self) -> int:
        """RQ hard limit per job. Worst case is a 2-hop route with up to ~4 tool runs (e.g. ffprobe,
        ffmpeg copy, ffmpeg re-encode; or two pandoc stages plus LibreOffice)."""
        return self.tool_timeout_seconds * 4 + 120

    @property
    def job_budget_seconds(self) -> int:
        """Wall-clock budget the converters may use in total: finishes before RQ's SIGALRM fires."""
        return self.job_timeout_seconds - 30

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()