import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app import converters  # noqa: F401  (registers all routes)
from app import registry
from app.errors import ConversionError
from app.fidelity import path_warnings

log = logging.getLogger(__name__)

BAD_FILE = "Could not convert this file. It may be corrupt or unsupported."


@dataclass
class ConversionResult:
    path: Path
    warnings: list[str]


def preview_warnings(src_fmt: str, dst_fmt: str) -> list[str]:
    path = registry.find_path(src_fmt, dst_fmt)
    return path_warnings(path) if path else []


def convert_file(
    src: Path,
    src_fmt: str,
    dst_fmt: str,
    out_dir: Path,
    options: dict | None = None,
    on_progress: Callable[[int], None] | None = None,
) -> ConversionResult:
    path = registry.find_path(src_fmt, dst_fmt)
    if path is None:
        raise ConversionError(f"We can't convert {src_fmt.upper()} to {dst_fmt.upper()} yet.")

    options = options or {}
    warnings = path_warnings(path)
    hops = len(path) - 1
    work = out_dir / "work"
    try:
        work.mkdir(parents=False, exist_ok=True)  # never recreate a job dir the cleanup sweep already removed
    except OSError as exc:
        log.warning("job work directory unavailable: %s", exc)
        raise ConversionError("This conversion could no longer be completed. Please upload the file again.") from exc
    current = src
    try:
        for i, (a, b) in enumerate(zip(path, path[1:])):
            target = out_dir / f"out.{b}" if i == hops - 1 else work / f"step{i}.{b}"
            fn = registry.direct(a, b)
            try:
                warnings.extend(fn(current, target, options))
            except ConversionError:
                raise
            except (ValueError, TypeError, KeyError, OSError) as exc:
                log.warning("converter %s->%s failed: %s", a, b, exc, exc_info=True)
                raise ConversionError(BAD_FILE) from exc
            if not target.exists():
                raise ConversionError("The converter produced no output.")
            current = target
            if on_progress:
                on_progress(int(100 * (i + 1) / hops))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return ConversionResult(current, list(dict.fromkeys(warnings)))
