"""Reading history of one tank."""

from __future__ import annotations

from kivy.properties import BooleanProperty, StringProperty

from ...core.report import measured_note, number, short_time, trimmed
from ..dialogs import confirm
from ..widgets import InfoRow
from .base import BaseScreen

LIMIT = 100


class HistoryScreen(BaseScreen):
    title = StringProperty()
    empty = BooleanProperty(True)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.tank_id = 0

    def setup(self, tank_id: int = 0, **_params) -> None:
        self.tank_id = tank_id

    def refresh(self) -> None:
        tank = self.db.tank(self.tank_id)
        if tank is None:
            self.app.home()
            return
        self.title = f"{tank.name} history"
        box = self.ids.rows
        box.clear_widgets()
        readings = self.db.readings(self.tank_id, LIMIT)
        self.empty = not readings
        for reading in readings:
            details = [short_time(reading.taken_at)]
            if reading.level is not None:
                details.append(f"{trimmed(reading.level, 2)} cm")
            if measured_note(reading):
                details.append(measured_note(reading))
            details += [
                f"{trimmed(reading.temperature, 1)} °C",
                f"{reading.density:.4f}",
                f"VCF {reading.vcf:.4f}",
            ]
            row = InfoRow(
                headline=(
                    f"{number(reading.mass, 3)} MT  ·  {number(reading.volume, 3)} m³"
                ),
                supporting="  ·  ".join(details),
                trailing_icon="delete-outline",
                payload=reading.id,
            )
            row.bind(on_trailing=lambda widget: self.delete(widget.payload))
            box.add_widget(row)

    def delete(self, reading_id: int) -> None:
        def really() -> None:
            self.db.delete_reading(reading_id)
            self.refresh()

        confirm("Delete this reading?", "Totals will use the previous one.", really)
