"""Preview of a sounding table found in an imported file."""

from __future__ import annotations

from typing import Optional

from kivy.properties import BooleanProperty, StringProperty

from ...core.models import LEVEL_SOUNDING, LEVEL_ULLAGE
from ...core.report import trimmed
from ...core.tables import TableError
from ...data.table_import import ParsedTable, TableImportError, parse_bytes
from ..dialogs import snack
from .base import BaseScreen

PREVIEW_HEAD = 6
PREVIEW_TAIL = 3


class ImportScreen(BaseScreen):
    filename = StringProperty()
    summary = StringProperty()
    warnings = StringProperty()
    preview = StringProperty()
    valid = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.tank_id = 0
        self.data = b""
        self.parsed: Optional[ParsedTable] = None
        self._loading = False

    def setup(self, tank_id: int = 0, data: bytes = b"", filename: str = "", **_p) -> None:
        self.tank_id = tank_id
        self.data = data
        self.filename = filename

    def refresh(self) -> None:
        ids = self.ids
        self._loading = True
        ids.unit.options = [("mm", "mm"), ("cm", "cm"), ("m", "m")]
        ids.kind.options = [(LEVEL_SOUNDING, "Sounding"), (LEVEL_ULLAGE, "Ullage")]
        self._parse(None)
        if self.parsed is not None:
            ids.unit.value = self.parsed.level_unit
            ids.kind.value = self.parsed.level_kind
        else:
            tank = self.db.tank(self.tank_id)
            ids.unit.value = "cm"
            ids.kind.value = tank.level_kind if tank else LEVEL_SOUNDING
        self._loading = False

    def unit_changed(self, unit: str) -> None:
        if not self._loading and unit:
            self._parse(unit)

    def _parse(self, unit: Optional[str]) -> None:
        self.parsed = None
        self.valid = False
        self.warnings = ""
        self.preview = ""
        try:
            parsed = parse_bytes(self.data, self.filename, unit)
            table = parsed.table
        except (TableImportError, TableError) as exc:
            self.summary = str(exc)
            return
        self.parsed = parsed
        self.valid = True
        self.summary = (
            f"{len(table.curve(table.trims[0]).levels)} levels  ·  "
            f"{trimmed(table.min_level, 2)}-{trimmed(table.max_level, 2)} cm  ·  "
            f"max {trimmed(table.capacity, 3)} m³"
        )
        if table.has_trim:
            trims = ", ".join(trimmed(trim, 2) for trim in table.trims)
            self.summary += f"\nTrim columns: {trims} m"
        self.warnings = "\n".join(parsed.warnings)

        trims = table.trims
        levels = sorted({level for _, level, _ in parsed.rows})
        volumes = {(trim, level): volume for trim, level, volume in parsed.rows}
        shown = levels
        if len(levels) > PREVIEW_HEAD + PREVIEW_TAIL:
            shown = levels[:PREVIEW_HEAD] + [None] + levels[-PREVIEW_TAIL:]
        lines = ["cm".rjust(8) + "".join(f"{trimmed(t, 2):>10}" for t in trims)]
        if len(trims) == 1:
            lines = ["cm".rjust(8) + "m³".rjust(10)]
        for level in shown:
            if level is None:
                lines.append("...".rjust(8))
                continue
            cells = "".join(
                f"{trimmed(volumes[(trim, level)], 3):>10}"
                if (trim, level) in volumes
                else " " * 10
                for trim in trims
            )
            lines.append(f"{trimmed(level, 2):>8}{cells}")
        self.preview = "\n".join(lines)

    def save(self) -> None:
        if self.parsed is None:
            return
        tank = self.db.tank(self.tank_id)
        if tank is None:
            self.app.home()
            return
        count = self.db.set_table(self.tank_id, self.parsed.rows)
        kind = self.ids.kind.value or tank.level_kind
        if kind != tank.level_kind:
            self.db.update_tank(
                tank.id, tank.name, tank.fuel_id, tank.mode, tank.density, kind,
                tank.capacity, tank.height,
            )
        snack(f"Table saved: {count} rows")
        self.app.back()
