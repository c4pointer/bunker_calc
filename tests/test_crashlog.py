import subprocess
import sys
import threading
from pathlib import Path

import pytest

from bunkercalc.services import crashlog

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def folder(tmp_path):
    yield str(tmp_path / "crash")
    crashlog.uninstall()


def run(code, folder):
    """Run code in a child process that records crashes into the folder."""
    script = (
        "from bunkercalc.services import crashlog\n"
        f"crashlog.install({folder!r})\n" + code
    )
    return subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, capture_output=True, timeout=30
    ).returncode


def test_clean_run_leaves_no_report(folder):
    assert run("crashlog.note('open tank')", folder) == 0
    crashlog.install(folder)
    assert crashlog.previous_report() == ""


def test_python_error_is_reported_once(folder):
    assert run("crashlog.note('open tank')\nraise KeyError('boom')", folder) != 0
    crashlog.install(folder)
    report = crashlog.previous_report()
    assert "KeyError: 'boom'" in report and "open tank" in report
    crashlog.uninstall()
    crashlog.install(folder)  # the next start is clean again
    assert crashlog.previous_report() == ""


def test_native_crash_is_reported(folder):
    code = "import os, signal\ncrashlog.note('tap')\nos.kill(os.getpid(), signal.SIGSEGV)"
    assert run(code, folder) != 0
    crashlog.install(folder)
    report = crashlog.previous_report()
    assert "Native crash" in report and "Segmentation fault" in report
    assert "tap" in report


def test_error_in_a_thread_is_reported(folder):
    crashlog.install(folder)

    def fail():
        raise RuntimeError("from a thread")

    thread = threading.Thread(target=fail)
    thread.start()
    thread.join()
    crashlog.uninstall()
    crashlog.install(folder)
    assert "from a thread" in crashlog.previous_report()


def test_note_without_install_is_harmless():
    crashlog.note("ignored")
