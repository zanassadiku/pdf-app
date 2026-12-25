import fakeredis
import pytest

import app.converters  # noqa: F401  (registers routes for every test)
import app.pdftools  # noqa: F401
from app.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path / "data",
        redis_url="redis://unused:6379/0",
        max_upload_mb=1,
        rate_limit_per_minute=1000,
        accounts_db_path=tmp_path / "accounts" / "accounts.db",
        stats_db_path=tmp_path / "stats.db",
        output_formats="",  # every route, so tests can reach any converter; test_offered_outputs covers the shortlist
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


@pytest.fixture(autouse=True)
def _out_dirs_exist(monkeypatch):
    """pipeline.convert_file no longer creates a missing job dir (a swept job must fail cleanly).
    Production always passes an existing dir; tests pass fresh tmp paths, so create them here.
    Tests of the real behaviour call pipeline.convert_file.__wrapped__."""
    import functools

    from app import pipeline

    real = pipeline.convert_file

    @functools.wraps(real)
    def wrapper(src, src_fmt, dst_fmt, out_dir, *a, **k):
        out_dir.mkdir(parents=True, exist_ok=True)
        return real(src, src_fmt, dst_fmt, out_dir, *a, **k)

    monkeypatch.setattr(pipeline, "convert_file", wrapper)


@pytest.fixture(autouse=True)
def _fast_scrypt(monkeypatch):
    """Real parameters cost ~100 ms per hash; tests use a tiny cost (verify reads n from the stored hash)."""
    from app import accounts

    monkeypatch.setattr(accounts, "SCRYPT_N", 2**4)
