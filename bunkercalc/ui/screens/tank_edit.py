"""Tank settings: name, fuel grade, mode, density and the sounding table."""

from __future__ import annotations

import re
from typing import Optional

from kivy.core.clipboard import Clipboard
from kivy.properties import BooleanProperty, ColorProperty, StringProperty

from ...core.models import (
    LEVEL_SOUNDING,
    LEVEL_ULLAGE,
    MODE_DIRECT,
    MODE_TABLE,
)
from ...core.report import trimmed
from ...data.db import StorageError
from ...data.table_import import table_to_csv
from ...services import files
from ..dialogs import confirm, parse_float, snack
from ..widgets import PopupMenu
from .base import BaseScreen


class TankEditScreen(BaseScreen):
    title = StringProperty("New tank")
    fuel_text = StringProperty()
    fuel_color = ColorProperty("#F2A33A")
    table_text = StringProperty()
    is_new = BooleanProperty(True)
    has_table = BooleanProperty(False)
    mode = StringProperty(MODE_TABLE)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.tank_id = 0
        self.fuel_id = 0
        self.new_fuel_id = 0
        self._menu: Optional[PopupMenu] = None

    def setup(self, tank_id: int = 0, fuel_id: int = 0, **_params) -> None:
        self.tank_id = tank_id
        self.new_fuel_id = fuel_id  # suggested for a new tank

    def refresh(self) -> None:
        ids = self.ids
        ids.mode.options = [(MODE_TABLE, "Sounding table"), (MODE_DIRECT, "Direct volume")]
        ids.kind.options = [(LEVEL_SOUNDING, "Sounding"), (LEVEL_ULLAGE, "Ullage")]
        tank = self.db.tank(self.tank_id) if self.tank_id else None
        fuels = self.db.fuels()
        if tank is None:
            self.tank_id = 0
            self.is_new = True
            self.title = "New tank"
            fuel = next((f for f in fuels if f.id == self.new_fuel_id), fuels[0])
            ids.name.text = ""
            ids.density.text = f"{fuel.density:.4f}"
            ids.capacity.text = ""
            ids.height.text = ""
            ids.mode.value = MODE_TABLE
            ids.kind.value = LEVEL_SOUNDING
        else:
            self.is_new = False
            self.title = tank.name
            fuel = self.db.fuel(tank.fuel_id)
            ids.name.text = tank.name
            ids.density.text = f"{tank.density:.4f}"
            ids.capacity.text = trimmed(tank.capacity, 3) if tank.capacity else ""
            ids.height.text = trimmed(tank.height, 2) if tank.height else ""
            ids.mode.value = tank.mode
            ids.kind.value = tank.level_kind
        self._set_fuel(fuel)
        self._describe_table()

    def _set_fuel(self, fuel) -> None:
        self.fuel_id = fuel.id
        self.fuel_text = f"{fuel.code}  -  {fuel.name}"
        self.fuel_color = fuel.color

    def _describe_table(self) -> None:
        table = self.db.table(self.tank_id) if self.tank_id else None
        self.has_table = table is not None
        if table is None:
            self.table_text = "No table yet. Import a CSV or XLSX file."
            return
        text = (
            f"{table.row_count} rows  ·  {trimmed(table.min_level, 2)}-"
            f"{trimmed(table.max_level, 2)} cm  ·  max {trimmed(table.capacity, 3)} m³"
        )
        if table.has_trim:
            trims = ", ".join(trimmed(trim, 2) for trim in table.trims)
            text += f"\nTrim columns: {trims} m"
        self.table_text = text

    # -- fuel grade --------------------------------------------------------

    def choose_fuel(self, caller) -> None:
        current = self.db.fuel(self.fuel_id)
        items = [
            {
                "text": f"{fuel.code}  -  {fuel.name}",
                "on_release": lambda fuel=fuel: self._pick_fuel(fuel, current),
            }
            for fuel in self.db.fuels()
        ]
        items.append({"text": "+ New fuel or oil", "on_release": self._new_fuel})
        self._menu = PopupMenu(caller=caller, items=items, menu_width=caller.width)
        self._menu.open()

    def _new_fuel(self) -> None:
        self._menu.dismiss()
        previous = self.db.fuel(self.fuel_id)
        self.manager.get_screen("settings").edit_fuel(
            0, lambda fuel_id: self._pick_fuel(self.db.fuel(fuel_id), previous)
        )

    def _pick_fuel(self, fuel, previous) -> None:
        self._menu.dismiss()
        density = parse_float(self.ids.density.text)
        # Follow the grade's default density unless the user typed their own.
        if density is None or abs(density - previous.density) < 1e-9:
            self.ids.density.text = f"{fuel.density:.4f}"
        self._set_fuel(fuel)

    # -- saving ------------------------------------------------------------

    def _store(self) -> bool:
        ids = self.ids
        density = parse_float(ids.density.text)
        if density is None:
            snack("Density is not a number")
            return False
        capacity = parse_float(ids.capacity.text) if ids.capacity.text.strip() else None
        if ids.capacity.text.strip() and (capacity is None or capacity <= 0):
            snack("Capacity is not a number")
            return False
        height = parse_float(ids.height.text) if ids.height.text.strip() else None
        if ids.height.text.strip() and (height is None or height <= 0):
            snack("Height is not a number")
            return False
        mode = ids.mode.value
        try:
            if self.tank_id:
                self.db.update_tank(
                    self.tank_id, ids.name.text, self.fuel_id, mode, density,
                    ids.kind.value, capacity if mode == MODE_DIRECT else None,
                    height,
                )
            else:
                self.tank_id = self.db.add_tank(
                    self.app.vessel_id, ids.name.text, self.fuel_id, mode, density,
                    ids.kind.value, capacity if mode == MODE_DIRECT else None,
                    height,
                )
        except StorageError as exc:
            snack(str(exc))
            return False
        self.is_new = False
        self.title = ids.name.text.strip()
        return True

    def save(self) -> None:
        if self._store():
            snack("Tank saved")
            self.app.back()

    def delete(self) -> None:
        if not self.tank_id:
            self.app.back()
            return

        def really() -> None:
            self.db.delete_tank(self.tank_id)
            snack("Tank deleted")
            self.app.home()

        confirm(
            f"Delete {self.title}?",
            "The sounding table and all readings of this tank will be removed.",
            really,
        )

    # -- sounding table ----------------------------------------------------

    def import_file(self) -> None:
        if not self._store():
            return
        files.pick_file(
            lambda data, name: self.app.go(
                "import", tank_id=self.tank_id, data=data, filename=name
            ),
            snack,
        )

    def import_clipboard(self) -> None:
        text = Clipboard.paste() or ""
        if not text.strip():
            snack("Clipboard is empty")
            return
        if not self._store():
            return
        self.app.go(
            "import", tank_id=self.tank_id, data=text.encode("utf-8"),
            filename="clipboard.txt",
        )

    def view_table(self) -> None:
        if self._store():
            self.app.go("table", tank_id=self.tank_id)

    def export_csv(self) -> None:
        table = self.db.table(self.tank_id) if self.tank_id else None
        if table is None:
            snack("Tank has no table")
            return
        vessel = self.app.vessel_name or "vessel"
        name = re.sub(r"[^\w.-]+", "_", f"{vessel}_{self.title}").strip("_") + ".csv"
        try:
            snack(files.export_file(name, table_to_csv(table), self.app.export_dir))
        except Exception as exc:
            snack(f"Export failed: {exc}")
