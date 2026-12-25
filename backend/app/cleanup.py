import logging
import os
import shutil
import stat
import threading
import time
from pathlib import Path

from app.config import get_settings
from app.jobs import JOB_ID_RE

log = logging.getLogger(__name__)
INTERVAL_SECONDS = 60


def _created_at(entry: Path, dir_mtime: float) -> float:
    """Age reference: the .created marker's mtime; the dir's own mtime if the marker is missing/unusable."""
    try:
        st = os.lstat(entry / ".created")
        if stat.S_ISREG(st.st_mode):
            return st.st_mtime
    except OSError:
        pass
    return dir_mtime


def _keep_until(entry: Path, created: float, max_keep_seconds: float | None) -> float | None:
    """A logged-in user's job expiry from its .keep_until marker; None when absent or unusable."""
    try:
        st = os.lstat(entry / ".keep_until")
        if not stat.S_ISREG(st.st_mode) or st.st_size > 64:
            return None
        value = float((entry / ".keep_until").read_text().strip())
    except (OSError, ValueError):
        return None
    if value != value or value in (float("inf"), float("-inf")):  # NaN or infinite
        return None
    if max_keep_seconds is not None:
        value = min(value, created + max_keep_seconds)  # relative to creation: a huge marker cannot keep a folder forever
    return value


def purge_expired(
    data_dir: Path, ttl_seconds: int, now: float | None = None, max_keep_seconds: float | None = None
) -> int:
    """Remove job folders older than ttl_seconds; return how many were removed.

    Only real (non-symlink) directories named like a job id directly inside data_dir are
    touched. Errors on a single entry are logged (without names) and skipped.
    """
    try:
        entries = list(os.scandir(data_dir))
    except FileNotFoundError:
        return 0
    except OSError:
        log.warning("cleanup could not list the data directory")  # no path or errno text in the log
        return 0
    now = time.time() if now is None else now
    removed = 0
    for de in entries:
        try:
            if not JOB_ID_RE.fullmatch(de.name):
                continue
            entry = Path(de.path)
            st = os.lstat(entry)  # lstat: never follow a symlink
            if not stat.S_ISDIR(st.st_mode):
                continue
            created = _created_at(entry, st.st_mtime)
            keep_until = _keep_until(entry, created, max_keep_seconds)
            if keep_until is not None:
                if now <= keep_until:
                    continue
            elif now - created <= ttl_seconds:
                continue
            shutil.rmtree(entry, ignore_errors=True)  # does not follow symlinks inside
            if not os.path.lexists(entry):
                removed += 1
            else:
                log.warning("could not fully remove an expired job folder")
        except FileNotFoundError:
            continue  # vanished mid-sweep
        except Exception:  # noqa: BLE001 - one bad entry must not stop the sweep
            log.warning("error while sweeping a job folder", exc_info=False)
    return removed


def sweep_once(data_dir: Path, ttl_seconds: int, now: float | None = None, max_keep_seconds: float | None = None) -> int:
    try:
        removed = purge_expired(data_dir, ttl_seconds, now, max_keep_seconds)
    except Exception:  # noqa: BLE001
        log.warning("cleanup sweep failed", exc_info=False)
        return 0
    if removed:
        log.info("removed %d expired job folders", removed)
    return removed


def run_forever(
    data_dir: Path,
    ttl_seconds: int,
    stop_event: threading.Event | None = None,
    interval: float = INTERVAL_SECONDS,
    max_keep_seconds: float | None = None,
) -> None:
    stop_event = stop_event or threading.Event()
    while not stop_event.is_set():
        sweep_once(data_dir, ttl_seconds, max_keep_seconds=max_keep_seconds)
        stop_event.wait(interval)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    run_forever(settings.data_dir, settings.job_ttl_seconds, max_keep_seconds=settings.job_ttl_seconds)  # no job outlives the 1-hour TTL


if __name__ == "__main__":
    main()
