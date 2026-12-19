"""Tank screen: enter a reading with the keypad, see volume and mass live."""

from __future__ import annotations

from typing import Optional

from kivy.properties import BooleanProperty, ColorProperty, StringProperty

from ...core.calc import Measurement, measure
from ...core.models import LEVEL_ULLAGE, MODE_DIRECT
from ...core.report import number, short_time, trimmed
from ...core.vcf import (
    CalculationError,
    normalize_density,
    volume_correction_factor,
)
from ..dialogs import parse_float, snack
from ..widgets import ValueField
from .base import BaseScreen

KEYS = (
    ("7", "7", ""), ("8", "8", ""), ("9", "9", ""), ("back", "", "backspace-outline"),
    ("4", "4", ""), ("5", "5", ""), ("6", "6", ""), ("clear", "C", ""),
    ("1", "1", ""), ("2", "2", ""), ("3", "3", ""), ("next", "", "keyboard-tab"),
    ("sign", "±", ""), ("0", "0", ""), (".", ".", ""), ("save", "Save", ""),
)
MAX_LENGTH = 8


class TankScreen(BaseScreen):
    title = StringProperty()
    fuel_code = StringProperty()
    fuel_color = ColorProperty("#F2A33A")
    subtitle = StringProperty()
    mass_text = StringProperty("-")
    volume_text = StringProperty()
    note_text = StringProperty()
    previous_text = StringProperty()
    has_error = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.tank_id = 0
        self.tank = None
        self.table = None
        self.capacity: Optional[float] = None
        self.measurement: Optional[Measurement] = None
        self.fields: dict[str, ValueField] = {}
        self.order: list[str] = []
        self.active = ""
        self._fresh: set[str] = set()

    def setup(self, tank_id: int = 0, **_params) -> None:
        self.tank_id = tank_id

    # -- loading -----------------------------------------------------------

    def refresh(self) -> None:
        tank = self.db.tank(self.tank_id)
        if tank is None:
            self.app.home()
            return
        self.tank = tank
        fuel = self.db.fuel(tank.fuel_id)
        vessel = self.db.vessel(tank.vessel_id)
        self.table = self.db.table(tank.id) if tank.mode != MODE_DIRECT else None
        self.capacity = self.db.tank_capacity(tank)
        last = self.db.last_reading(tank.id)

        self.title = tank.name
        self.fuel_code = fuel.code
        self.fuel_color = fuel.color
        if tank.mode == MODE_DIRECT:
            self.subtitle = "Volume is read from the gauge"
            if self.capacity:
                self.subtitle += f"  ·  max {trimmed(self.capacity, 2)} m³"
        elif self.table is None:
            self.subtitle = "No sounding table yet - open the tank settings"
        else:
            self.subtitle = (
                f"Table {trimmed(self.table.min_level, 2)}-"
                f"{trimmed(self.table.max_level, 2)} cm  ·  "
                f"max {trimmed(self.table.capacity, 2)} m³"
            )

        if last is None:
            self.previous_text = "No previous reading"
        else:
            level = (
                f"{trimmed(last.level, 2)} cm  ·  " if last.level is not None else ""
            )
            self.previous_text = (
                f"Previous: {level}{number(last.volume, 2)} m³  ·  "
                f"{number(last.mass, 2)} MT  ·  {short_time(last.taken_at)}"
            )

        # Fields.
        if tank.mode == MODE_DIRECT:
            first = ("level", "Volume", "m³", "0")
        else:
            label = "Ullage" if tank.level_kind == LEVEL_ULLAGE else "Sounding"
            hint = trimmed(last.level, 2) if last and last.level is not None else "0"
            first = ("level", label, "cm", hint)
        specs = [first, ("temp", "Temp", "°C", "15")]
        specs.append(("density", "Density 15 °C", "", "0.9500"))
        if self.table is not None and self.table.has_trim:
            specs.append(("trim", "Trim", "m", "0"))
        values = {
            "level": "",
            "temp": trimmed(last.temperature, 1) if last else "15",
            "density": f"{tank.density:.4f}",
            "trim": trimmed(vessel.trim, 2) if vessel else "0",
        }

        box = self.ids.fields
        box.clear_widgets()
        self.fields = {}
        self.order = []
        for key, label, unit, placeholder in specs:
            field = ValueField(
                key=key, label=label, unit=unit, placeholder=placeholder,
                text=values[key],
            )
            field.bind(on_release=lambda widget: self.activate(widget.key))
            self.fields[key] = field
            self.order.append(key)
            box.add_widget(field)
        # Prefilled values are replaced by the first key press.
        self._fresh = {key for key in self.order if values[key]}
        self.activate("level")
        self._build_keypad()
        self.recalculate()

    def _build_keypad(self) -> None:
        pad = self.ids.keypad
        if pad.children:
            return
        from ..widgets import KeyButton

        for key, text, icon in KEYS:
            button = KeyButton(key=key, text=text, icon=icon, accent=key == "save")
            button.bind(on_release=lambda widget: self.press(widget.key))
            pad.add_widget(button)

    # -- keypad ------------------------------------------------------------

    def activate(self, key: str) -> None:
        self.active = key
        for name, field in self.fields.items():
            field.active = name == key

    def press(self, key: str) -> None:
        if key == "save":
            self.save()
            return
        if key == "next":
            index = self.order.index(self.active)
            self.activate(self.order[(index + 1) % len(self.order)])
            return
        field = self.fields[self.active]
        text = field.text
        fresh = self.active in self._fresh
        if key == "clear":
            text = ""
        elif key == "back":
            text = "" if fresh else text[:-1]
        elif key == "sign":
            if self.active in ("temp", "trim"):
                text = text[1:] if text.startswith("-") else "-" + text
        elif key == ".":
            if fresh:
                text = ""
            if "." not in text:
                text = (text or "0") + "."
        else:
            if fresh:
                text = ""
            if len(text) < MAX_LENGTH:
                text = key if text == "0" else text + key
        self._fresh.discard(self.active)
        field.text = text
        self.recalculate()

    # -- calculation -------------------------------------------------------

    def _value(self, key: str) -> Optional[float]:
        field = self.fields.get(key)
        return parse_float(field.text) if field is not None else None

    def recalculate(self) -> None:
        self.measurement = None
        self.has_error = False
        for field in self.fields.values():
            field.invalid = False
        tank = self.tank

        level = self._value("level")
        if level is None:
            self.mass_text = "-"
            self.volume_text = ""
            what = "volume" if tank.mode == MODE_DIRECT else "level"
            self.note_text = f"Enter the {what}"
            return

        problem = ""
        density = self._value("density")
        temp = self._value("temp")
        try:
            rho = normalize_density(density)
        except CalculationError as exc:
            self.fields["density"].invalid = True
            problem = str(exc)
        else:
            try:
                volume_correction_factor(rho, temp)
            except CalculationError as exc:
                self.fields["temp"].invalid = True
                problem = str(exc)
        trim = self._value("trim") if "trim" in self.fields else 0.0
        if not problem and trim is None:
            self.fields["trim"].invalid = True
            problem = "Trim is not a number"

        if not problem:
            try:
                self.measurement = measure(
                    tank.mode, self.table, level, temp, density, trim or 0.0,
                    self.capacity if tank.mode == MODE_DIRECT else None,
                )
            except CalculationError as exc:
                self.fields["level"].invalid = True
                problem = str(exc)

        if problem:
            self.has_error = True
            self.mass_text = "-"
            self.volume_text = ""
            self.note_text = problem
            return

        result = self.measurement.result
        self.mass_text = f"{number(result.mass_mt, 3)} MT"
        self.volume_text = (
            f"{number(result.volume_observed_m3, 3)} m³ observed  ·  "
            f"{number(result.volume15_m3, 3)} m³ at 15 °C"
        )
        note = f"VCF {result.vcf:.4f}  ·  density in air {result.wcf:.4f}"
        if self.measurement.trim_clamped:
            note += (
                f"\nTrim is outside the table, "
                f"{trimmed(self.measurement.trim, 2)} m used"
            )
        self.note_text = note

    def save(self) -> None:
        measurement = self.measurement
        if measurement is None:
            snack(self.note_text or "Nothing to save")
            return
        result = measurement.result
        density = result.density15_kg_m3 / 1000.0
        self.db.add_reading(
            self.tank.id,
            level=measurement.level,
            trim=measurement.trim,
            temperature=result.temperature_c,
            density=density,
            volume=result.volume_observed_m3,
            vcf=result.vcf,
            mass=result.mass_mt,
        )
        if abs(density - self.tank.density) > 1e-9:
            self.db.set_tank_density(self.tank.id, density)
        if "trim" in self.fields:
            self.db.set_vessel_trim(self.tank.vessel_id, self._value("trim") or 0.0)
        snack(f"{self.tank.name}: {number(result.mass_mt, 3)} MT saved")
        self.app.back()
