"""Sounding table viewer and row editor."""

from __future__ import annotations

from kivy.properties import NumericProperty, StringProperty
from kivy.uix.behaviors import ButtonBehavior
from kivymd.uix.boxlayout import MDBoxLayout

from ...core.report import trimmed
from ...core.tables import TableError
from ..dialogs import form, parse_float, snack
from .base import BaseScreen


class TableRow(ButtonBehavior, MDBoxLayout):
    level = NumericProperty(0)
    level_text = StringProperty()
    volume_text = StringProperty()


class TableScreen(BaseScreen):
    title = StringProperty()
    header = StringProperty()

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.tank_id = 0
        self.trims: tuple[float, ...] = (0.0,)
        self.points: dict[tuple[float, float], float] = {}

    def setup(self, tank_id: int = 0, **_params) -> None:
        self.tank_id = tank_id

    def refresh(self) -> None:
        tank = self.db.tank(self.tank_id)
        if tank is None:
            self.app.home()
            return
        self.title = f"{tank.name} table"
        table = self.db.table(self.tank_id)
        self.trims = table.trims if table else (0.0,)
        self.points = (
            {(trim, level): volume for trim, level, volume in table.rows()}
            if table
            else {}
        )
        self._show()

    def _show(self) -> None:
        levels = sorted({level for _, level in self.points})
        if len(self.trims) > 1:
            trims = "  ·  ".join(trimmed(trim, 2) for trim in self.trims)
            self.header = f"Level, cm  /  volume, m³ at trim {trims} m"
        elif levels:
            self.header = f"{len(levels)} rows: level, cm  /  volume, m³"
        else:
            self.header = "The table is empty. Add rows or import a file."
        self.ids.rows.data = [
            {
                "level": level,
                "level_text": trimmed(level, 2),
                "volume_text": "  ·  ".join(
                    trimmed(self.points[(trim, level)], 3)
                    if (trim, level) in self.points
                    else "-"
                    for trim in self.trims
                ),
            }
            for level in levels
        ]

    def _store(self) -> None:
        rows = [(trim, level, volume) for (trim, level), volume in self.points.items()]
        if rows:
            self.db.set_table(self.tank_id, rows)
        else:
            self.db.clear_table(self.tank_id)
        self._show()

    def _volume_fields(self, level=None) -> list[dict]:
        fields = []
        for index, trim in enumerate(self.trims):
            label = "Volume, m³"
            if len(self.trims) > 1:
                label += f" at trim {trimmed(trim, 2)} m"
            value = self.points.get((trim, level)) if level is not None else None
            fields.append(
                {
                    "key": f"v{index}",
                    "label": label,
                    "text": trimmed(value, 3) if value is not None else "",
                    "numeric": True,
                }
            )
        return fields

    def _apply(self, level: float, values: dict) -> str | None:
        volumes = {}
        for index, trim in enumerate(self.trims):
            text = values[f"v{index}"].strip()
            if not text:
                continue
            volume = parse_float(text)
            if volume is None or volume < 0:
                return "Volume must be a positive number"
            volumes[trim] = volume
        if not volumes:
            return "Enter a volume"
        backup = dict(self.points)
        for trim in self.trims:
            self.points.pop((trim, level), None)
        for trim, volume in volumes.items():
            self.points[(trim, level)] = volume
        try:
            self._store()
        except TableError as exc:
            self.points = backup
            return str(exc)
        return None

    def add_row(self) -> None:
        def accept(values: dict):
            level = parse_float(values["level"])
            if level is None or level < 0:
                return "Level must be a positive number"
            return self._apply(level, values)

        form(
            "Add row",
            [{"key": "level", "label": "Level, cm", "numeric": True}]
            + self._volume_fields(),
            accept,
            ok="Add",
        )

    def edit_row(self, level: float) -> None:
        def remove() -> None:
            for trim in self.trims:
                self.points.pop((trim, level), None)
            self._store()
            snack("Row deleted")

        form(
            f"Level {trimmed(level, 2)} cm",
            self._volume_fields(level),
            lambda values: self._apply(level, values),
            extra=("Delete", remove),
        )
