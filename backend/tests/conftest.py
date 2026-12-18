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


from fastapi.testclient import TestClient  # noqa: E402

from app import tasks  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.deps import get_enqueue, get_redis  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def make_client(settings, redis_client):
    def factory(run_inline: bool = True):
        def enqueue(job_id):
            if run_inline:
                tasks.run_conversion(job_id, redis_client=redis_client, settings=settings)

        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_redis] = lambda: redis_client
        app.dependency_overrides[get_enqueue] = lambda: enqueue
        return TestClient(app)

    yield factory
    app.dependency_overrides.clear()
