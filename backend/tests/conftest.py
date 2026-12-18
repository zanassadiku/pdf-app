import fakeredis
import pytest

import app.converters  # noqa: F401  (registers routes for every test)
from app.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path / "data",
        redis_url="redis://unused:6379/0",
        max_upload_mb=1,
        rate_limit_per_minute=1000,
    )


@pytest.fixture
def redis_client():
    return fakeredis.FakeRedis(server=fakeredis.FakeServer(), decode_responses=True)
