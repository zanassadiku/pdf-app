import contextlib
import contextvars
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from app.config import get_settings
from app.errors import ConversionError

log = logging.getLogger(__name__)


class ToolTimeoutError(ConversionError):
    """A tool ran past its time limit."""


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=15,
            )
    except Exception:  # noqa: BLE001 - best effort, fall back to killing the direct child
        pass
    try:
        proc.kill()
    except OSError:
        pass


# Wall-clock deadline (time.monotonic) shared by every run() inside one job, so the whole job fits
# its RQ time limit however many tools the route chains.
_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar("tool_deadline", default=None)


@contextlib.contextmanager
def job_budget(seconds: float):
    token = _deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)


def _effective_timeout(timeout: int | None) -> float:
    limit = float(timeout or get_settings().tool_timeout_seconds)
    deadline = _deadline.get()
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ToolTimeoutError("The job ran out of time")
        limit = min(limit, remaining)
    return limit


def run(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    timeout = _effective_timeout(timeout)
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=(os.name == "posix"),
        )
    except FileNotFoundError as exc:
        raise ConversionError(f"{cmd[0]} is not installed on this server") from exc
    except OSError as exc:
        log.warning("could not start %s: %s", cmd[0], exc)
        raise ConversionError(f"{cmd[0]} could not be started on this server") from exc
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_tree(proc)
        try:
            proc.communicate(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        raise ToolTimeoutError(f"{cmd[0]} timed out after {int(timeout)}s") from exc
    except BaseException:
        # Anything else (RQ's JobTimeoutException from SIGALRM, KeyboardInterrupt, SystemExit ...):
        # never leave the child - or its process group, e.g. soffice.bin - running.
        _kill_tree(proc)
        try:
            proc.communicate(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        raise
    if proc.returncode != 0:
        # Only tool name + exit code at warning level: stderr can echo user content (file names, text).
        log.warning("%s exited with %s", cmd[0], proc.returncode)
        log.debug("%s stderr tail: %s", cmd[0], (stderr or "").strip()[-500:])
        raise ConversionError(f"{cmd[0]} failed to convert this file.")
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


# Hardening for untrusted documents. LibreOffice has no sandbox flag, so the fresh profile is
# pre-seeded with registrymodifications.xcu. Keys used (all standard registry items; the enum values
# below are the ones LibreOffice's own sources define - the schema defaults in main.xcd confirm them:
# Writer default 1, Calc default 2, both "on request"):
#  - Common/Security/Scripting MacroSecurityLevel=3 (very high) and DisableMacrosExecution=true:
#    documents must never run macros.
#  - Writer/Content/Update Link: 0=always, 1=on request, 2=NEVER  -> 2.
#  - Calc/Content/Update Link:   0=always, 1=NEVER,      2=on request -> 1.
#    (Both were wrongly 0 = "always refresh linked files" before Task 12 final review.)
#  - Calc/Formula/Load OOXMLRecalcMode and ODFRecalcMode: 0=always, 1=NEVER, 2=prompt -> 1, so cached
#    values are used and formulas are not re-evaluated against external references on load.
#  - Common/Security/Scripting BlockUntrustedRefererLinks=true: verified against real LibreOffice
#    (Task 12) to be the setting that stops externally LINKED images (file:///...) from being
#    loaded into the output; embedded images still render.
_XCU_ITEMS = [
    ("/org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel", "int", "3"),
    ("/org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution", "boolean", "true"),
    ("/org.openoffice.Office.Common/Security/Scripting", "BlockUntrustedRefererLinks", "boolean", "true"),
    ("/org.openoffice.Office.Writer/Content/Update", "Link", "int", "2"),
    ("/org.openoffice.Office.Calc/Content/Update", "Link", "int", "1"),
    ("/org.openoffice.Office.Calc/Formula/Load", "OOXMLRecalcMode", "int", "1"),
    ("/org.openoffice.Office.Calc/Formula/Load", "ODFRecalcMode", "int", "1"),
]


def _seed_profile(profile: Path) -> None:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
             'xmlns:xs="http://www.w3.org/2001/XMLSchema" '
             'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">']
    for path, name, typ, value in _XCU_ITEMS:
        lines.append(
            f'<item oor:path="{path}"><prop oor:name="{name}" oor:op="fuse">'
            f'<value xs:type="xs:{typ}">{value}</value></prop></item>'
        )
    lines.append("</oor:items>")
    user = profile / "user"
    user.mkdir(parents=True, exist_ok=True)
    (user / "registrymodifications.xcu").write_text("\n".join(lines), encoding="utf-8")


def soffice_convert(
    src: Path,
    dst: Path,
    infilter: str | None = None,
    filter_name: str | None = None,
) -> None:
    """Convert `src` to the type given by `dst`'s extension using headless LibreOffice."""
    profile = outdir = None
    try:
        profile = Path(tempfile.mkdtemp(prefix="lo-profile-"))
        outdir = Path(tempfile.mkdtemp(prefix="lo-out-"))
        _seed_profile(profile)
        target = dst.suffix.lstrip(".") + (f":{filter_name}" if filter_name else "")
        cmd = ["soffice", "--headless", "--norestore", f"-env:UserInstallation={profile.as_uri()}"]
        if infilter:
            cmd.append(f"--infilter={infilter}")
        cmd += ["--convert-to", target, "--outdir", str(outdir), str(src)]
        run(cmd)
        produced = outdir / (src.stem + dst.suffix)
        if not produced.exists():
            raise ConversionError("LibreOffice produced no output")
        shutil.move(str(produced), str(dst))
    except OSError as exc:
        log.warning("soffice file handling failed: %s", exc)
        raise ConversionError("The file could not be converted on this server.") from exc
    finally:
        for d in (profile, outdir):
            if d is not None:
                shutil.rmtree(d, ignore_errors=True)
