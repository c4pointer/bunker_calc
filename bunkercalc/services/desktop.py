"""What a desktop needs and a phone does not: window, folders, file dialogs.

Nothing here imports Kivy at module level, because :func:`prepare` has to run
before Kivy creates its window.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

APP = "bunkercalc"
DEFAULT_SIZE = (1200, 800)
MIN_SIZE = (400, 600)
MAX_SIZE = (10_000, 10_000)

_dialog_open = threading.Lock()


class DialogError(Exception):
    """The system dialog could not be shown."""


def data_dir() -> Path:
    """The folder Kivy uses as ``user_data_dir`` on Linux."""
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / APP


def _window_file() -> Path:
    return data_dir() / "window.json"


def window_size() -> tuple[int, int]:
    """Size of the window when the app was last closed."""
    try:
        width, height = json.loads(_window_file().read_text(encoding="utf-8"))
        width, height = int(width), int(height)
    except (OSError, ValueError, TypeError, OverflowError):
        return DEFAULT_SIZE
    return (
        max(MIN_SIZE[0], min(width, MAX_SIZE[0])),
        max(MIN_SIZE[1], min(height, MAX_SIZE[1])),
    )


def save_window_size(width: float, height: float) -> None:
    try:
        _window_file().write_text(json.dumps([int(width), int(height)]), encoding="utf-8")
    except OSError:
        pass  # only a convenience


def restore_library_path() -> None:
    """Undo what the packed app changes for the programs it starts.

    PyInstaller points LD_LIBRARY_PATH to the packed libraries. The browser
    and the file dialogs of the system must not load those.
    """
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is not None:
        os.environ["LD_LIBRARY_PATH"] = original
    elif hasattr(sys, "_MEIPASS"):
        os.environ.pop("LD_LIBRARY_PATH", None)


def prepare() -> None:
    """Set up folders and the window; call before importing the user interface."""
    restore_library_path()
    # Kivy creates only the last folder of the path and fails without ~/.config.
    data_dir().mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("KIVY_NO_ARGS", "1")
    os.environ.setdefault("SDL_VIDEO_X11_WMCLASS", APP)
    from kivy.config import Config

    width, height = window_size()
    Config.set("graphics", "width", str(width))
    Config.set("graphics", "height", str(height))
    Config.set("graphics", "minimum_width", str(MIN_SIZE[0]))
    Config.set("graphics", "minimum_height", str(MIN_SIZE[1]))
    # Escape means "back"; it must not close the window on the home screen.
    Config.set("kivy", "exit_on_escape", "0")
    # The right button would leave red dots of an imitated second finger.
    Config.set("input", "mouse", "mouse,disable_multitouch")


# -- folders ---------------------------------------------------------------


def documents_dir() -> Path:
    """The Documents folder, whatever it is called in the user's language."""
    base = Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser()
    try:
        text = (base / "user-dirs.dirs").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    found = re.search(r'^XDG_DOCUMENTS_DIR="(.+)"', text, re.MULTILINE)
    if found:
        folder = Path(found.group(1).replace("$HOME", str(Path.home())))
        if folder.is_dir():
            return folder
    return Path.home() / "Documents"


def fallback_path(filename: str) -> Path:
    """A free name in Documents/BunkerCalc, for systems without dialogs."""
    folder = documents_dir() / "BunkerCalc"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    stem, dot, suffix = filename.partition(".")
    number = 1
    while path.exists():
        number += 1
        path = folder / f"{stem} ({number}){dot}{suffix}"
    return path


# -- system dialogs --------------------------------------------------------


def dialog_tool() -> Optional[str]:
    """The program that shows the dialogs of the user's desktop."""
    tools = ["zenity", "kdialog"]
    if "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        tools.reverse()
    return next((tool for tool in tools if shutil.which(tool)), None)


def dialog_command(tool: str, title: str, save_as: Optional[Path] = None) -> list[str]:
    if tool == "kdialog":
        action = (
            ["--getsavefilename", str(save_as)] if save_as
            else ["--getopenfilename", str(Path.home())]
        )
        return ["kdialog", "--title", title, *action]
    command = ["zenity", "--file-selection", f"--title={title}"]
    if save_as:
        command += ["--save", "--confirm-overwrite", f"--filename={save_as}"]
    return command


def ask_path(title: str, save_as: Optional[Path] = None) -> Optional[Path]:
    """Show the dialog and wait; ``None`` when the user cancelled it."""
    tool = dialog_tool()
    if tool is None:
        raise DialogError("no program for file dialogs is installed")
    try:
        # No timeout: the user may take any time to choose a file.
        result = subprocess.run(
            dialog_command(tool, title, save_as),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
        )
    except (OSError, UnicodeDecodeError) as exc:
        raise DialogError(str(exc)) from exc
    path = result.stdout.removesuffix("\n")
    if result.returncode == 0 and path:
        return Path(path)
    if result.returncode == 1:
        return None
    raise DialogError(f"{tool} failed with code {result.returncode}: {result.stderr[-200:]}")


def ask_in_background(
    title: str,
    save_as: Optional[Path],
    on_answer: Callable[[Optional[Path], Optional[DialogError]], None],
) -> bool:
    """Ask without freezing the window; the answer comes on another thread.

    Returns ``False`` when a dialog is open already.
    """
    if not _dialog_open.acquire(blocking=False):
        return False

    def work() -> None:
        path, error = None, None
        try:
            path = ask_path(title, save_as)
        except DialogError as exc:
            error = exc
        finally:
            _dialog_open.release()
        on_answer(path, error)

    threading.Thread(target=work, daemon=True).start()
    return True
