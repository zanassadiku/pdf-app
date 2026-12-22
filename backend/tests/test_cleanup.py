import os
import threading

import pytest

from app import cleanup, jobs


def make(settings, age_seconds, now):
    job_id, d = jobs.allocate(settings)
    (d / "out.json").write_text("{}")
    stamp = now - age_seconds
    os.utime(d / ".created", (stamp, stamp))
    return d


def test_purges_only_expired_job_folders(settings):
    now = 1_000_000.0
    old = make(settings, 3601, now)
    fresh = make(settings, 60, now)
    stray = settings.data_dir / "not-a-job"
    stray.mkdir()
    removed = cleanup.purge_expired(settings.data_dir, 3600, now=now)
    assert removed == 1
    assert not old.exists() and fresh.exists() and stray.exists()


def test_missing_data_dir_is_fine(tmp_path):
    assert cleanup.purge_expired(tmp_path / "nope", 3600) == 0


def test_orphan_without_marker_uses_dir_mtime(settings):
    now = 1_000_000.0
    old = make(settings, 10, now)
    (old / ".created").unlink()
    os.utime(old, (now - 7200, now - 7200))
    young = make(settings, 10, now)
    (young / ".created").unlink()
    os.utime(young, (now - 5, now - 5))
    assert cleanup.purge_expired(settings.data_dir, 3600, now=now) == 1
    assert not old.exists() and young.exists()


def test_ignores_files_and_near_miss_names(settings):
    now = 1_000_000.0
    settings.data_dir.mkdir(parents=True)
    f = settings.data_dir / ("a" * 32)
    f.write_text("x")
    os.utime(f, (0, 0))
    upper = settings.data_dir / ("c" * 31)
    upper.mkdir()
    os.utime(upper, (0, 0))
    assert cleanup.purge_expired(settings.data_dir, 3600, now=now) == 0
    assert f.exists() and upper.exists()


def test_symlink_not_followed(settings, tmp_path):
    now = 1_000_000.0
    settings.data_dir.mkdir(parents=True)
    target = tmp_path / "outside"
    target.mkdir()
    (target / "keep.txt").write_text("keep")
    os.utime(target, (0, 0))
    link = settings.data_dir / ("b" * 32)
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    assert cleanup.purge_expired(settings.data_dir, 3600, now=now) == 0
    assert (target / "keep.txt").exists()


def test_symlink_inside_job_dir_target_preserved(settings, tmp_path):
    now = 1_000_000.0
    old = make(settings, 9999, now)
    target = tmp_path / "outside2"
    target.mkdir()
    (target / "keep.txt").write_text("keep")
    try:
        (old / "link").symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    assert cleanup.purge_expired(settings.data_dir, 3600, now=now) == 1
    assert not old.exists() and (target / "keep.txt").exists()


def test_bad_entry_does_not_stop_sweep(settings, monkeypatch):
    now = 1_000_000.0
    a = make(settings, 9999, now)
    b = make(settings, 9999, now)
    real = cleanup.shutil.rmtree

    def flaky(path, *args, **kw):
        if os.path.basename(path) == a.name:
            raise PermissionError("boom")
        return real(path, *args, **kw)

    monkeypatch.setattr(cleanup.shutil, "rmtree", flaky)
    assert cleanup.purge_expired(settings.data_dir, 3600, now=now) == 1
    assert a.exists() and not b.exists()


def test_dir_vanishing_mid_sweep(settings, monkeypatch):
    now = 1_000_000.0
    a = make(settings, 9999, now)
    real = os.lstat

    def vanish(p, *args, **kw):
        if os.path.basename(str(p)) == a.name:
            raise FileNotFoundError(p)
        return real(p, *args, **kw)

    monkeypatch.setattr(cleanup.os, "lstat", vanish)
    assert cleanup.purge_expired(settings.data_dir, 3600, now=now) == 0


def test_run_forever_stops_and_sweeps(settings):
    now = __import__("time").time()
    old = make(settings, 9999, now)
    stop = threading.Event()
    t = threading.Thread(target=cleanup.run_forever, args=(settings.data_dir, 3600, stop, 0.01))
    t.start()
    for _ in range(200):
        if not old.exists():
            break
        stop.wait(0.01)
    stop.set()
    t.join(timeout=5)
    assert not t.is_alive() and not old.exists()


def _job(data_dir, name, created_age, keep_until=None):
    import time

    d = data_dir / name
    d.mkdir(parents=True)
    created = d / ".created"
    created.touch()
    os.utime(created, (time.time() - created_age,) * 2)
    if keep_until is not None:
        (d / ".keep_until").write_text(repr(float(keep_until)))
    return d


def test_marker_in_the_future_keeps_an_old_folder(tmp_path):
    import time

    d = _job(tmp_path, "a" * 32, created_age=7200, keep_until=time.time() + 3600)
    assert cleanup.purge_expired(tmp_path, 3600, max_keep_seconds=86400) == 0 and d.exists()


def test_marker_in_the_past_removes_a_young_folder(tmp_path):
    import time

    d = _job(tmp_path, "b" * 32, created_age=10, keep_until=time.time() - 5)
    assert cleanup.purge_expired(tmp_path, 3600, max_keep_seconds=86400) == 1 and not d.exists()


def test_marker_far_in_the_future_is_clamped(tmp_path):
    import time

    d = _job(tmp_path, "c" * 32, created_age=90000, keep_until=time.time() + 10**9)
    assert cleanup.purge_expired(tmp_path, 3600, max_keep_seconds=86400) == 1 and not d.exists()


@pytest.mark.parametrize("content", ["garbage", "", "nan", "inf", "-1e999"])
def test_garbage_markers_fall_back_to_the_age_rule(tmp_path, content):
    d = _job(tmp_path, "d" * 32, created_age=7200)
    (d / ".keep_until").write_text(content)
    assert cleanup.purge_expired(tmp_path, 3600, max_keep_seconds=86400) == 1 and not d.exists()


def test_a_symlinked_marker_is_ignored(tmp_path):
    import time

    d = _job(tmp_path, "e" * 32, created_age=7200)
    target = tmp_path / "elsewhere.txt"
    target.write_text(repr(time.time() + 3600))
    try:
        (d / ".keep_until").symlink_to(target)
    except OSError:
        pytest.skip("symlinks not available")
    assert cleanup.purge_expired(tmp_path, 3600, max_keep_seconds=86400) == 1 and not d.exists()
