import time
from collections.abc import Callable
from functools import lru_cache

from fastapi import Depends, HTTPException, Request
from redis import Redis

from app.config import Settings, get_settings
from app.registry import MAX_HOPS


@lru_cache
def _redis(url: str, timeout: float) -> Redis:
    return Redis.from_url(url, decode_responses=True, socket_timeout=timeout, socket_connect_timeout=timeout)


def get_redis(settings: Settings = Depends(get_settings)) -> Redis:
    return _redis(settings.redis_url, settings.redis_timeout_seconds)


def get_enqueue(settings: Settings = Depends(get_settings)) -> Callable[[str], None]:
    def enqueue(job_id: str) -> None:
        from rq import Queue  # imported lazily: rq does not import on Windows dev machines

        # RQ needs a connection that returns bytes, unlike our decoded one.
        queue = Queue("conversions", connection=Redis.from_url(
                settings.redis_url,
                socket_timeout=settings.redis_timeout_seconds,
                socket_connect_timeout=settings.redis_timeout_seconds,
            ),
        )
        queue.enqueue(
            "app.tasks.run_conversion",
            job_id,
            job_timeout=settings.tool_timeout_seconds * MAX_HOPS + 120,
            result_ttl=0,
            failure_ttl=settings.job_ttl_seconds,
        )

    return enqueue


def rate_limit(
    request: Request,
    r: Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> None:
    # NOTE: keys on the TCP peer address. Behind nginx/a proxy every client shares the proxy's IP,
    # so X-Forwarded-For must be trusted (from the proxy only) before this is effective in production.
    ip = request.client.host if request.client else "unknown"
    key = f"rate:{ip}:{int(time.time() // 60)}"
    pipe = r.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, 70)
    count = pipe.execute()[0]
    if count > settings.rate_limit_per_minute:
        raise HTTPException(status_code=429, detail="Too many conversions. Please wait a minute and try again.")
