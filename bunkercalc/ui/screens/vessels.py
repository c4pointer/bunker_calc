"""Vessel list: switch, create, rename, export, import and delete vessels."""

from __future__ import annotations

import os
import re
from typing import Optional

from kivy.logger import Logger
from kivymd.uix.menu import MDDropdownMenu

from ...data import vessel_io
from ...data.db import StorageError
from ...services import files
from ..dialogs import confirm, form, snack
from ..widgets import InfoRow
from .base import BaseScreen

SQLITE_MAGIC = b"SQLite format 3\x00"


class VesselsScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._menu: Optional[MDDropdownMenu] = None

    def refresh(self) -> None:
        box = self.ids.rows
        box.clear_widgets()
        for vessel in self.db.vessels():
            count = len(self.db.tanks(vessel.id))
            selected = vessel.id == self.app.vessel_id
            row = InfoRow(
                headline=vessel.name,
                supporting=f"{count} tank{'s' if count != 1 else ''}",
                icon="check-circle" if selected else "ferry",
                trailing_icon="dots-vertical",
                payload=vessel.id,
            )
            row.bind(
                on_release=lambda widget: self.app.select_vessel(widget.payload),
                on_trailing=self.open_menu,
            )
            box.add_widget(row)

    # -- per vessel menu ---------------------------------------------------

    def open_menu(self, row: InfoRow) -> None:
        vessel_id = row.payload
        actions = (
            ("Rename", self.rename),
            ("Export to file", self.export),
            ("Delete", self.delete),
        )
        items = [
            {"text": text, "on_release": lambda action=action: self._run(action, vessel_id)}
            for text, action in actions
        ]
        self._menu = MDDropdownMenu(caller=row.children[0], items=items)
        self._menu.open()

    def _run(self, action, vessel_id: int) -> None:
        self._menu.dismiss()
        action(vessel_id)

    def rename(self, vessel_id: int) -> None:
        vessel = self.db.vessel(vessel_id)

        def accept(values: dict):
            try:
                self.db.rename_vessel(vessel_id, values["name"])
            except StorageError as exc:
                return str(exc)
            if vessel_id == self.app.vessel_id:
                self.app.select_vessel(vessel_id, navigate=False)
            self.refresh()
            return None

        form(
            "Rename vessel",
            [{"key": "name", "label": "Vessel name", "text": vessel.name}],
            accept,
        )

    def export(self, vessel_id: int) -> None:
        vessel = self.db.vessel(vessel_id)
        name = re.sub(r"[^\w.-]+", "_", vessel.name).strip("_") + ".bunkercalc.json"
        try:
            text = vessel_io.dumps(vessel_io.export_vessel(self.db, vessel_id))
            snack(files.export_file(name, text, self.app.export_dir))
        except Exception as exc:
            snack(f"Export failed: {exc}")

    def delete(self, vessel_id: int) -> None:
        vessel = self.db.vessel(vessel_id)

        def really() -> None:
            self.db.delete_vessel(vessel_id)
            if vessel_id == self.app.vessel_id:
                remaining = self.db.vessels()
                self.app.select_vessel(
                    remaining[0].id if remaining else 0, navigate=False
                )
            snack(f"{vessel.name} deleted")
            self.refresh()

        confirm(
            f"Delete {vessel.name}?",
            "All tanks, sounding tables and readings of this vessel will be "
            "removed. Export the vessel first if you may need it again.",
            really,
        )

    # -- new vessels -------------------------------------------------------

    def new_vessel(self) -> None:
        def accept(values: dict):
            try:
                vessel_id = self.db.add_vessel(values["name"])
            except StorageError as exc:
                return str(exc)
            self.app.select_vessel(vessel_id)
            return None

        form("New vessel", [{"key": "name", "label": "Vessel name"}], accept, ok="Create")

    def import_file(self) -> None:
        files.pick_file(self._imported, snack)

    def _imported(self, data: bytes, filename: str) -> None:
        try:
            if data.startswith(SQLITE_MAGIC):
                vessel_data = self._read_legacy(data, filename)
            else:
                vessel_data = vessel_io.loads(data.decode("utf-8-sig", "replace"))
            summary = vessel_io.check_vessel(vessel_data)
        except Exception as exc:  # the file may be broken in any way
            self._import_failed(exc)
            return
        lines = [f"{summary.tanks} tanks, {summary.rows} table rows."]
        if summary.warnings:
            lines += ["", "Please check:", *summary.warnings[:6]]
            if len(summary.warnings) > 6:
                lines.append(f"... and {len(summary.warnings) - 6} more")
        confirm(
            f"Import {summary.name}?",
            "\n".join(lines),
            lambda: self._import(vessel_data),
            yes="Import",
        )

    @staticmethod
    def _import_failed(exc: Exception) -> None:
        if not isinstance(exc, (vessel_io.VesselFileError, StorageError)):
            Logger.exception("vessels: import failed")
        snack(str(exc)[:200] or "The file cannot be imported")

    def _import(self, vessel_data: dict) -> None:
        try:
            vessel_id = vessel_io.import_vessel(self.db, vessel_data)
        except Exception as exc:
            self._import_failed(exc)
            return
        vessel = self.db.vessel(vessel_id)
        snack(f"{vessel.name} imported")
        self.app.select_vessel(vessel_id)

    def _read_legacy(self, data: bytes, filename: str) -> dict:
        """BunkerCalc 1.x kept every vessel in its own SQLite file."""
        path = os.path.join(self.app.cache_dir, "legacy_import.db")
        with open(path, "wb") as out:
            out.write(data)
        try:
            stem = os.path.splitext(os.path.basename(filename))[0]
            name = stem.replace("_", " ").strip().title() or "Imported vessel"
            return vessel_io.read_legacy_db(path, name)
        finally:
            os.remove(path)
