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

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ConversionError) as ei:
            tools.run([sys.executable, "-c", "import sys; sys.stderr.write('/secret/path'); sys.exit(2)"])
    assert "/secret/path" not in str(ei.value)
    # user-controlled stderr text is debug-only; warnings carry just tool name + exit code
    assert all("/secret/path" not in r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING)
    assert "/secret/path" in caplog.text
    assert any("exited with 2" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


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


def test_soffice_profile_is_seeded_with_hardening(tmp_path):
    tools._seed_profile(tmp_path)
    xcu = (tmp_path / "user" / "registrymodifications.xcu").read_text(encoding="utf-8")
    import xml.dom.minidom
    xml.dom.minidom.parseString(xcu)  # well-formed
    for key in ("MacroSecurityLevel", "DisableMacrosExecution"):
        assert key in xcu
    assert 'oor:name="MacroSecurityLevel" oor:op="fuse"><value xs:type="xs:int">3<' in xcu
    assert 'DisableMacrosExecution" oor:op="fuse"><value xs:type="xs:boolean">true<' in xcu
    # enum values: Writer Link 2 = never; Calc Link 1 = never; recalc 1 = never (0 would mean ALWAYS)
    assert ('<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse">'
            '<value xs:type="xs:int">2<') in xcu
    assert ('<item oor:path="/org.openoffice.Office.Calc/Content/Update"><prop oor:name="Link" oor:op="fuse">'
            '<value xs:type="xs:int">1<') in xcu
    for mode in ("OOXMLRecalcMode", "ODFRecalcMode"):
        assert (f'<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="{mode}" oor:op="fuse">'
                '<value xs:type="xs:int">1<') in xcu
    assert 'BlockUntrustedRefererLinks" oor:op="fuse"><value xs:type="xs:boolean">true<' in xcu


def test_soffice_convert_seeds_profile_before_running(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, *a, **k):
        profile = next(c for c in cmd if c.startswith("-env:UserInstallation=")).split("=", 1)[1]
        from urllib.request import url2pathname
        from urllib.parse import urlparse
        seen["xcu"] = (Path(url2pathname(urlparse(profile).path)) / "user" / "registrymodifications.xcu").exists()
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        (outdir / "in.pdf").write_bytes(b"%PDF")

    from pathlib import Path
    monkeypatch.setattr(tools, "run", fake_run)
    src = tmp_path / "in.txt"
    src.write_text("x")
    tools.soffice_convert(src, tmp_path / "out.pdf")
    assert seen["xcu"] is True
