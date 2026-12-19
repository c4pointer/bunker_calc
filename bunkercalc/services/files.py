"""Platform file access: pick a file, share text, export a file.

On Android everything goes through the Storage Access Framework and
MediaStore, so the app needs no storage permission at all.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Union

from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.logger import Logger
from kivy.utils import platform

IS_ANDROID = platform == "android"

# References kept so that Android callbacks are not garbage collected.
_keep_alive: list = []


def pick_file(
    on_picked: Callable[[bytes, str], None], on_error: Callable[[str], None]
) -> None:
    """Let the user choose a file; calls ``on_picked(data, name)`` on the UI thread."""
    if IS_ANDROID:
        _pick_android(on_picked, on_error)
    else:
        _pick_desktop(on_picked, on_error)


def _pick_android(on_picked, on_error) -> None:
    from androidstorage4kivy import Chooser, SharedStorage

    def chosen(uris) -> None:
        try:
            if not uris:
                return
            path = SharedStorage().copy_from_shared(uris[0])
            if not path:
                raise OSError("file could not be read")
            data = Path(path).read_bytes()
            name = os.path.basename(path)
            try:
                os.remove(path)
            except OSError:
                pass
        except Exception as exc:  # the picker may hand out anything
            Logger.exception("files: reading the picked file failed")
            message = f"Cannot read the file: {exc}"
            Clock.schedule_once(lambda dt: on_error(message))
            return
        Clock.schedule_once(lambda dt: on_picked(data, name))

    chooser = Chooser(chosen)
    _keep_alive[:] = [chooser]
    chooser.choose_content("*/*")


def _pick_desktop(on_picked, on_error) -> None:
    from kivymd.uix.filemanager import MDFileManager

    def close(*_args) -> None:
        manager.close()

    def select(path: str) -> None:
        manager.close()
        if os.path.isdir(path):
            return
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            on_error(f"Cannot read the file: {exc}")
            return
        on_picked(data, os.path.basename(path))

    manager = MDFileManager(exit_manager=close, select_path=select)
    _keep_alive[:] = [manager]
    manager.show(os.path.expanduser("~"))


def share_text(text: str) -> str:
    """Share plain text; returns a short message for the user."""
    if IS_ANDROID:
        from androidstorage4kivy import ShareSheet

        ShareSheet().share_plain_text(text)
        return ""
    Clipboard.copy(text)
    return "Copied to clipboard"


def copy_text(text: str) -> str:
    Clipboard.copy(text)
    return "Copied to clipboard"


def export_file(filename: str, content: Union[str, bytes], work_dir: str) -> str:
    """Save a file where the user can reach it and offer to share it.

    Returns a short message describing where the file went.
    """
    os.makedirs(work_dir, exist_ok=True)
    path = os.path.join(work_dir, filename)
    Path(path).write_bytes(
        content if isinstance(content, bytes) else content.encode("utf-8")
    )
    if IS_ANDROID:
        from android import api_version
        from androidstorage4kivy import SharedStorage, ShareSheet

        if api_version < 29:
            from android.permissions import Permission, check_permission
            from android.permissions import request_permissions

            if not check_permission(Permission.WRITE_EXTERNAL_STORAGE):
                request_permissions([Permission.WRITE_EXTERNAL_STORAGE])
                return "Allow storage access, then export again"
        uri = SharedStorage().copy_to_shared(path)
        if uri is None:
            raise OSError("the file could not be saved to shared storage")
        ShareSheet().share_file(uri)
        return f"Saved to Documents/BunkerCalc/{filename}"
    return f"Saved to {path}"
