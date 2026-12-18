import sys

import pytest

from app import tools
from app.errors import ConversionError


def test_run_returns_output():
    p = tools.run([sys.executable, "-c", "print('hi')"])
    assert p.stdout.strip() == "hi"


def test_run_nonzero_exit_raises():
    with pytest.raises(ConversionError, match="failed"):
        tools.run([sys.executable, "-c", "import sys; sys.stderr.write('boom'); sys.exit(2)"])


def test_run_missing_tool_raises():
    with pytest.raises(ConversionError, match="not installed"):
        tools.run(["definitely-not-a-real-tool-xyz"])


def test_run_timeout_raises():
    with pytest.raises(ConversionError, match="timed out"):
        tools.run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1)


def test_run_os_error_is_wrapped(monkeypatch):
    import subprocess

    def boom(*a, **k):
        raise PermissionError("secret path /x/y")

    monkeypatch.setattr(subprocess, "Popen", boom)
    with pytest.raises(ConversionError) as ei:
        tools.run(["whatever"])
    assert "/x/y" not in str(ei.value)


def test_failure_message_has_no_stderr(caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        with pytest.raises(ConversionError) as ei:
            tools.run([sys.executable, "-c", "import sys; sys.stderr.write('/secret/path'); sys.exit(2)"])
    assert "/secret/path" not in str(ei.value)
    assert "/secret/path" in caplog.text


def test_timeout_kills_child_process_tree(tmp_path):
    marker = tmp_path / "alive"
    child = "import sys,time,pathlib; time.sleep(3); pathlib.Path(sys.argv[1]).write_text('x')"
    code = (
        "import subprocess,sys,time\n"
        f"subprocess.Popen([sys.executable,'-c',{child!r},sys.argv[1]])\n"
        "time.sleep(10)\n"
    )
    with pytest.raises(ConversionError, match="timed out"):
        tools.run([sys.executable, "-c", code, str(marker)], timeout=1)
    import time

    time.sleep(4)
    assert not marker.exists()
