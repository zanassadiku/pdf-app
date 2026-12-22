from dataclasses import dataclass

from app.accounts import User
from app.config import Settings


@dataclass(frozen=True)
class Limits:
    max_upload_mb: int
    rate_per_minute: int
    ttl_seconds: int

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def retention_hours(self) -> int:
        return max(1, self.ttl_seconds // 3600)

    def public(self) -> dict:
        return {"max_upload_mb": self.max_upload_mb, "retention_hours": self.retention_hours, "rate_per_minute": self.rate_per_minute}


def limits_for(user: User | None, settings: Settings) -> Limits:
    if user is None:
        return Limits(settings.max_upload_mb, settings.rate_limit_per_minute, settings.job_ttl_seconds)
    return Limits(settings.user_max_upload_mb, settings.user_rate_limit_per_minute, settings.user_job_ttl_seconds)
