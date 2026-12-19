"""Keep a record of crashes so that they can be shown on the next start.

A phone gives its user nothing when a Python app dies: the window simply
closes. This module writes two kinds of trouble to the private data folder:
uncaught Python exceptions, and the Python stack at the moment a native
library crashed (``faulthandler``). It also keeps the last user actions.

Only the standard library is used, so it can be installed before anything
else is imported.
"""

from __future__ import annotations

import faulthandler
import os
import sys
import threading
import traceback
from datetime import datetime
from typing import Optional

PYTHON_FILE = "crash_python.txt"
NATIVE_FILE = "crash_native.txt"
TRAIL_FILE = "crash_trail.txt"
MAX_REPORT = 12_000

_folder: Optional[str] = None
_previous = ""
_native_log = None  # faulthandler writes to it from a signal handler
_trail = None


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as source:
            return source.read().strip()
    except OSError:
        return ""


def _collect(folder: str) -> str:
    """Build the report of the previous run; empty when it did not crash."""
    python = _read(os.path.join(folder, PYTHON_FILE))
    native = _read(os.path.join(folder, NATIVE_FILE))
    if not python and not native:
        return ""
    parts = [_read(os.path.join(folder, TRAIL_FILE))]
    if python:
        parts.append("Python error:\n" + python[-MAX_REPORT:])
    if native:
        parts.append("Native crash:\n" + native[:MAX_REPORT])
    return "\n\n".join(part for part in parts if part)


def write_exception(kind, value, trace) -> None:
    if _folder is None:
        return
    try:
        with open(os.path.join(_folder, PYTHON_FILE), "a", encoding="utf-8") as out:
            out.write("".join(traceback.format_exception(kind, value, trace)))
    except OSError:
        pass


def _hook(kind, value, trace) -> None:
    write_exception(kind, value, trace)
    sys.__excepthook__(kind, value, trace)


def _thread_hook(args) -> None:
    if args.exc_type is not SystemExit:
        write_exception(args.exc_type, args.exc_value, args.exc_traceback)
    threading.__excepthook__(args)


def install(folder: str) -> None:
    """Remember the previous run's crash, then start recording this run."""
    global _folder, _previous, _native_log, _trail
    os.makedirs(folder, exist_ok=True)
    _previous = _collect(folder)
    _folder = folder
    try:
        os.remove(os.path.join(folder, PYTHON_FILE))
    except OSError:
        pass
    _trail = open(os.path.join(folder, TRAIL_FILE), "w", encoding="utf-8")
    _native_log = open(os.path.join(folder, NATIVE_FILE), "w", encoding="utf-8")
    faulthandler.enable(file=_native_log, all_threads=True)
    sys.excepthook = _hook
    threading.excepthook = _thread_hook


def uninstall() -> None:
    """Stop recording (used by tests)."""
    global _folder, _previous, _native_log, _trail
    if _folder is None:
        return
    faulthandler.disable()
    sys.excepthook = sys.__excepthook__
    threading.excepthook = threading.__excepthook__
    for stream in (_native_log, _trail):
        stream.close()
    _folder = _native_log = _trail = None
    _previous = ""


def note(text: str) -> None:
    """Record a user action or a fact about the device."""
    if _trail is None:
        return
    try:
        _trail.write(f"{datetime.now():%H:%M:%S} {text}\n")
        _trail.flush()
    except (OSError, ValueError):
        pass


def previous_report() -> str:
    """The crash report of the previous run, or an empty string."""
    return _previous
