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
