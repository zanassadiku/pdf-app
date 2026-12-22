"""Daily allowance for visitors who are not logged in: `guest_daily_limit` uploads per address per UTC day.

Logged-in users have no daily allowance. A conversion or a PDF tool run counts once, however many files it takes,
and only once the job is accepted: a rejected upload (wrong type, too large) costs nothing.
"""

import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from redis import Redis

from app.config import Settings, get_settings
from app.deps import get_redis, rate_key_for
from app.session import current_user

_TWO_DAYS = 2 * 24 * 3600


def _today() -> str:
    return time.strftime("%Y%m%d", time.gmtime())


def _key(request: Request) -> str:
    who = rate_key_for(request.client.host) if request.client else "unknown"
    return f"guestquota:{who}:{_today()}"


def _used(r: Redis, key: str) -> int:
    try:
        return int(r.get(key) or 0)
    except ValueError:
        return 0


def limit_message(limit: int) -> str:
    return (
        f"You've used your {limit} free conversions for today. "
        "Log in (it's free) to keep converting without a daily limit, or come back tomorrow."
    )


@dataclass
class GuestQuota:
    """`consume()` once the job is accepted. A no-op for logged-in users."""

    r: Redis | None
    key: str | None

    def consume(self) -> None:
        if self.r is None or self.key is None:
            return
        pipe = self.r.pipeline(transaction=True)
        pipe.incr(self.key)
        pipe.expire(self.key, _TWO_DAYS)
        pipe.execute()


def guest_quota(
    request: Request,
    r: Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
    user=Depends(current_user),
) -> GuestQuota:
    """Refuse the upload before any work is done on it if this visitor has no conversions left today."""
    if user is not None:
        return GuestQuota(None, None)
    key = _key(request)
    if _used(r, key) >= settings.guest_daily_limit:
        raise HTTPException(status_code=429, detail=limit_message(settings.guest_daily_limit))
    return GuestQuota(r, key)


def status_for(request: Request, r: Redis, settings: Settings, user) -> dict:
    """What the page shows: {"limit": None} for logged-in users, else the limit, used and remaining for today."""
    if user is not None:
        return {"limit": None, "used": 0, "remaining": None}
    used = min(_used(r, _key(request)), settings.guest_daily_limit)
    return {"limit": settings.guest_daily_limit, "used": used, "remaining": settings.guest_daily_limit - used}
