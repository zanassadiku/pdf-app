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