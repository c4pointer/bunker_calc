import json
import os
import stat
import threading
from pathlib import Path

import pytest

from bunkercalc.services import desktop


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)
    return tmp_path


def program(folder: Path, name: str, script: str) -> None:
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def tools(home, monkeypatch):
    folder = home / "tools"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))
    return folder


@pytest.mark.parametrize(
    "stored, expected",
    [
        (None, desktop.DEFAULT_SIZE),
        ("nonsense", desktop.DEFAULT_SIZE),
        ("[900]", desktop.DEFAULT_SIZE),
        ('{"a": 1}', desktop.DEFAULT_SIZE),
        ("[Infinity, 5]", desktop.DEFAULT_SIZE),
        ("[1000, 700]", (1000, 700)),
        ("[10, 10]", desktop.MIN_SIZE),
        ("[99999999, 700]", (desktop.MAX_SIZE[0], 700)),
    ],
)
def test_window_size(stored, expected):
    if stored is not None:
        desktop.data_dir().mkdir(parents=True)
        (desktop.data_dir() / "window.json").write_text(stored)
    assert desktop.window_size() == expected


def test_window_size_is_remembered():
    desktop.save_window_size(1, 2)  # without the folder: no error
    desktop.data_dir().mkdir(parents=True)
    desktop.save_window_size(1024.0, 768.0)
    assert desktop.window_size() == (1024, 768)


def test_documents_folder_in_another_language(home):
    assert desktop.documents_dir() == home / "Documents"
    (home / ".config").mkdir()
    (home / ".config/user-dirs.dirs").write_text('# x\nXDG_DOCUMENTS_DIR="$HOME/Papers"\n')
    assert desktop.documents_dir() == home / "Documents"  # does not exist
    (home / "Papers").mkdir()
    assert desktop.documents_dir() == home / "Papers"


def test_fallback_never_overwrites(home):
    first = desktop.fallback_path("a.bunkercalc.json")
    first.write_text("x")
    assert first == home / "Documents/BunkerCalc/a.bunkercalc.json"
    assert desktop.fallback_path("a.bunkercalc.json").name == "a (2).bunkercalc.json"


def test_dialog_of_the_desktop_is_used(tools, monkeypatch):
    assert desktop.dialog_tool() is None
    program(tools, "zenity", "exit 0")
    program(tools, "kdialog", "exit 0")
    assert desktop.dialog_tool() == "zenity"
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    assert desktop.dialog_tool() == "kdialog"


def test_answers_of_the_dialog(tools):
    with pytest.raises(desktop.DialogError):
        desktop.ask_path("Open")
    program(tools, "zenity", 'echo "/tmp/My file .csv"')
    assert desktop.ask_path("Open") == Path("/tmp/My file .csv")
    program(tools, "zenity", "exit 1")
    assert desktop.ask_path("Open") is None
    program(tools, "zenity", "echo broken >&2; exit 5")
    with pytest.raises(desktop.DialogError, match="broken"):
        desktop.ask_path("Open")


@pytest.mark.parametrize("tool", ["zenity", "kdialog"])
def test_file_name_is_passed_as_one_argument(tool):
    path = Path("/home/x/My; $(ship) report.pdf")
    command = desktop.dialog_command(tool, "Save", path)
    assert sum(str(path) in part for part in command) == 1


def test_only_one_dialog_at_a_time(tools):
    program(tools, "zenity", "read line < fifo; exit 1".replace("fifo", str(tools / "fifo")))
    os.mkfifo(tools / "fifo")
    done = threading.Event()
    assert desktop.ask_in_background("Open", None, lambda *answer: done.set())
    assert not desktop.ask_in_background("Open", None, lambda *answer: None)
    (tools / "fifo").write_text("go\n")
    assert done.wait(5)
    assert desktop._dialog_open.acquire(timeout=1)
    desktop._dialog_open.release()


def test_started_programs_get_the_library_path_of_the_system(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI1")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/opt/lib")
    desktop.restore_library_path()
    assert os.environ["LD_LIBRARY_PATH"] == "/opt/lib"
    monkeypatch.setattr(desktop.sys, "_MEIPASS", "/tmp/_MEI1", raising=False)
    desktop.restore_library_path()
    assert "LD_LIBRARY_PATH" not in os.environ


def test_window_file_is_plain_json(home):
    desktop.data_dir().mkdir(parents=True)
    desktop.save_window_size(800, 600)
    assert json.loads((desktop.data_dir() / "window.json").read_text()) == [800, 600]
