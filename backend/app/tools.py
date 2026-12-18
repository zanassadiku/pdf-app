import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import get_settings
from app.errors import ConversionError


def run(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    timeout = timeout or get_settings().tool_timeout_seconds
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ConversionError(f"{cmd[0]} timed out after {timeout}s") from exc
    except FileNotFoundError as exc:
        raise ConversionError(f"{cmd[0]} is not installed on this server") from exc
    if proc.returncode != 0:
        raise ConversionError(f"{cmd[0]} failed to convert this file.")
    return proc


def soffice_convert(
    src: Path,
    dst: Path,
    infilter: str | None = None,
    filter_name: str | None = None,
) -> None:
    """Convert `src` to the type given by `dst`'s extension using headless LibreOffice."""
    profile = Path(tempfile.mkdtemp(prefix="lo-profile-"))
    outdir = Path(tempfile.mkdtemp(prefix="lo-out-"))
    try:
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
    finally:
        shutil.rmtree(profile, ignore_errors=True)
        shutil.rmtree(outdir, ignore_errors=True)
