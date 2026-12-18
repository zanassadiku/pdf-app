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

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()