import logging
import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

from app.config import get_settings
from app.errors import ConversionError

log = logging.getLogger(__name__)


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


def run(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    timeout = timeout or get_settings().tool_timeout_seconds
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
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
        raise ConversionError(f"{cmd[0]} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        log.warning("%s exited with %s: %s", cmd[0], proc.returncode, (stderr or "").strip()[-500:])
        raise ConversionError(f"{cmd[0]} failed to convert this file.")
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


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
