"""Tank screen: enter a reading with the keypad, see volume and mass live."""

from __future__ import annotations

from typing import Optional

from kivy.properties import BooleanProperty, ColorProperty, StringProperty

from ...core.calc import Measurement, measure, opposite_level
from ...core.models import LEVEL_SOUNDING, LEVEL_ULLAGE, MODE_DIRECT
from ...core.report import number, short_time, trimmed
from ...core.vcf import (
    PRODUCT_FUEL,
    CalculationError,
    normalize_density,
    volume_correction_factor,
)
from ..dialogs import confirm, parse_float, snack
from ..widgets import ValueField
from .base import BaseScreen

KEYS = (
    ("7", "7", ""), ("8", "8", ""), ("9", "9", ""), ("back", "", "backspace-outline"),
    ("4", "4", ""), ("5", "5", ""), ("6", "6", ""), ("clear", "C", ""),
    ("1", "1", ""), ("2", "2", ""), ("3", "3", ""), ("next", "", "keyboard-tab"),
    ("sign", "±", ""), ("0", "0", ""), (".", ".", ""), ("save", "Save", ""),
)
MAX_LENGTH = 8
KEY_CODES = {  # physical keys that do not type a character
    8: "back", 127: "clear", 9: "next", 13: "save", 271: "save",
    266: ".", 269: "sign", **{256 + digit: str(digit) for digit in range(10)},
}
CHARACTERS = {".": ".", ",": ".", "-": "sign", **{digit: digit for digit in "0123456789"}}
KIND_LABELS = {LEVEL_SOUNDING: "Sounding", LEVEL_ULLAGE: "Ullage"}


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
        self.height_cm: Optional[float] = None  # reference height of the tank
        self.product = PRODUCT_FUEL
        self.input_kind = LEVEL_SOUNDING  # what the level field holds now
        self.measurement: Optional[Measurement] = None
        self.fields: dict[str, ValueField] = {}
        self.order: list[str] = []
        self.active = ""
        self._fresh: set[str] = set()
        self._edited = False  # whether anything was typed since opening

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
        self.product = fuel.product
        vessel = self.db.vessel(tank.vessel_id)
        self.table = self.db.table(tank.id) if tank.mode != MODE_DIRECT else None
        self.capacity = self.db.tank_capacity(tank)
        last = self.db.last_reading(tank.id)
        self.height_cm = None
        self.input_kind = tank.level_kind
        if self.table is not None:
            self.height_cm = tank.height or self.table.max_level
            self.input_kind = tank.input_kind or tank.level_kind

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
            if tank.height:
                self.subtitle += f"  ·  height {trimmed(tank.height, 2)} cm"

        if last is None:
            self.previous_text = "Nothing saved yet"
        else:
            level = (
                f"{trimmed(last.level, 2)} cm  ·  " if last.level is not None else ""
            )
            self.previous_text = (
                f"Last saved: {level}{number(last.volume, 2)} m³  ·  "
                f"{number(last.mass, 2)} MT  ·  {short_time(last.taken_at)}"
            )

        # Fields.
        if tank.mode == MODE_DIRECT:
            first = ("level", "Volume", "m³", "0")
        else:
            hint = "0"
            if last and last.level is not None:
                hint = self._swapped_text(last.level) if self._is_converted() else (
                    trimmed(last.level, 2)
                )
            first = ("level", KIND_LABELS[self.input_kind], "cm", hint or "0")
        specs = [first, ("temp", "Temp", "°C", "15")]
        specs.append(("density", "Density 15 °C", "", "0.9500"))
        if self.table is not None and self.table.has_trim:
            specs.append(("trim", "Trim", "m", "0"))
        values = {
            "level": self._saved_level(last),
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
            if key == "level" and self.height_cm is not None:
                field.icon = "swap-horizontal"
            field.bind(on_release=lambda widget: self.field_tapped(widget.key))
            self.fields[key] = field
            self.order.append(key)
            box.add_widget(field)
        # Prefilled values are replaced by the first key press.
        self._fresh = {key for key in self.order if values[key]}
        self._edited = False
        self.activate("level")
        self.build_keypad()
        self.recalculate()
        if self.fields["level"].invalid:
            # The saved level does not fit a table or height changed since.
            self.fields["level"].text = ""
            self.recalculate()

    def _saved_level(self, last) -> str:
        """The level of the last reading, the way it is entered now."""
        if last is None:
            return ""
        if self.tank.mode == MODE_DIRECT:
            return trimmed(last.volume, 3)
        if last.level is None:  # the tank was a direct one back then
            return ""
        known = last.levels.get(self.input_kind)
        if known is not None:
            return trimmed(known, 4)
        return self._swapped_text(last.level)

    def build_keypad(self) -> None:
        pad = self.ids.keypad
        if pad.children:
            return
        from ..widgets import KeyButton

        for key, text, icon in KEYS:
            button = KeyButton(key=key, text=text, icon=icon, accent=key == "save")
            button.bind(on_release=lambda widget: self.press(widget.key))
            pad.add_widget(button)

    # -- keypad ------------------------------------------------------------

    def commit(self) -> None:
        self.store_density()

    def store_density(self) -> bool:
        """Keep an edited density as the tank's own, with or without a reading.

        Every tank holds its own fuel, so the density is a property of the
        tank. An invalid value is ignored. Returns whether it has changed.
        """
        field = self.fields.get("density")
        if field is None or self.tank is None:
            return False
        try:
            density = round(normalize_density(parse_float(field.text), self.product) / 1000.0, 6)
        except CalculationError:
            return False
        if abs(density - self.tank.density) < 1e-7:
            return False
        self.db.set_tank_density(self.tank.id, density)
        self.tank = self.db.tank(self.tank.id)
        snack(f"{self.tank.name}: density {density:.4f} saved")
        return True

    def activate(self, key: str) -> None:
        if self.active == "density" and key != "density":
            self.store_density()
        if key != self.active and key in self.fields and self.fields[key].text:
            # Coming back to a field starts a new number. Digits added to the
            # old one could make a wrong value that still looks valid.
            self._fresh.add(key)
        self.active = key
        for name, field in self.fields.items():
            field.active = name == key

    def field_tapped(self, key: str) -> None:
        """Select a field; tapping the selected level field swaps its meaning."""
        if key == "level" and self.active == "level" and self.height_cm is not None:
            self.swap_level_kind()
        else:
            self.activate(key)

    # -- sounding and ullage -----------------------------------------------

    def _is_converted(self) -> bool:
        """Whether the entered level is not the level used by the table."""
        return self.height_cm is not None and self.input_kind != self.tank.level_kind

    def _swapped_text(self, level: float) -> str:
        try:
            return trimmed(opposite_level(level, self.height_cm), 4)
        except CalculationError:
            return ""

    def swap_level_kind(self) -> None:
        """Switch between sounding and ullage.

        The entered number is converted as well, so it still describes the
        same fuel level and a tap by mistake cannot change the result.
        """
        field = self.fields["level"]
        level = self._value("level")
        hint = parse_float(field.placeholder)
        self.input_kind = (
            LEVEL_ULLAGE if self.input_kind == LEVEL_SOUNDING else LEVEL_SOUNDING
        )
        field.label = KIND_LABELS[self.input_kind]
        field.text = self._swapped_text(level) if level is not None else ""
        if self.db.last_reading(self.tank.id) is not None and hint is not None:
            field.placeholder = self._swapped_text(hint) or "0"
        if field.text:
            self._fresh.add("level")
        self.db.set_tank_input(self.tank.id, self.input_kind)
        self.recalculate()

    def key_pressed(self, key: int, codepoint: Optional[str], modifiers) -> bool:
        if {"ctrl", "alt", "meta"} & set(modifiers or ()):
            return False
        # The number pad has codes of its own; its characters are not reliable.
        name = KEY_CODES.get(key) or CHARACTERS.get(codepoint or "")
        if name is None or not self.fields or self.app.manager.transition.is_active:
            return False
        if name == "next" and "shift" in (modifiers or ()):
            index = self.order.index(self.active)
            self.activate(self.order[index - 1])
            return True
        if name == "sign" and self.active in self._fresh:
            if self.active not in ("temp", "trim"):
                return True
            self.fields[self.active].text = ""  # "-5" typed over an old value
        self.press(name)
        return True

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
            text = text[:-1]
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
        self._edited = True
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

        density = self._value("density")
        problem = ""
        try:
            rho = normalize_density(density, self.product)
        except CalculationError as exc:
            self.fields["density"].invalid = True
            problem = str(exc)

        level = self._value("level")
        if level is None:
            self.mass_text = "-"
            self.volume_text = ""
            self.has_error = bool(problem)
            if problem:
                self.note_text = problem
            elif tank.mode == MODE_DIRECT:
                self.note_text = "Enter the volume"
            elif self.height_cm is None:
                self.note_text = "Enter the level"
            else:
                other = LEVEL_SOUNDING if self.input_kind == LEVEL_ULLAGE else LEVEL_ULLAGE
                self.note_text = (
                    f"Enter the {self.input_kind}, or tap the field for {other}"
                )
            return

        temp = self._value("temp")
        if not problem:
            try:
                volume_correction_factor(rho, temp, self.product)
            except CalculationError as exc:
                self.fields["temp"].invalid = True
                problem = str(exc)
        trim = self._value("trim") if "trim" in self.fields else 0.0
        if not problem and trim is None:
            self.fields["trim"].invalid = True
            problem = "Trim is not a number"

        if not problem:
            entered = level
            try:
                if self._is_converted():
                    level = opposite_level(entered, self.height_cm)
                self.measurement = measure(
                    tank.mode, self.table, level, temp, density, trim or 0.0,
                    self.capacity if tank.mode == MODE_DIRECT else None,
                    self.product,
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
        if self._is_converted():
            note = (
                f"{trimmed(self.height_cm, 2)} - {trimmed(entered, 2)} = "
                f"{tank.level_kind} {trimmed(level, 2)} cm\n{note}"
            )
        if self.measurement.trim_clamped:
            note += (
                f"\nTrim is outside the table, "
                f"{trimmed(self.measurement.trim, 2)} m used"
            )
        self.note_text = note

    def save(self) -> None:
        density_changed = self.store_density()
        measurement = self.measurement
        if measurement is None:
            if density_changed and self._value("level") is None:
                return  # only the density was meant to be saved
            snack(self.note_text or "Nothing to save")
            return
        last = self.db.last_reading(self.tank.id)
        if last is not None and not self._edited and not density_changed:
            confirm(
                "Save the same reading again?",
                f"Nothing was changed since {short_time(last.taken_at)}. Saving "
                "stores these values with the current time.",
                self._store_reading,
                yes="Save",
            )
        else:
            self._store_reading()

    def _store_reading(self) -> None:
        measurement = self.measurement
        result = measurement.result
        self.db.add_reading(
            self.tank.id,
            level=measurement.level,
            trim=measurement.trim,
            temperature=result.temperature_c,
            density=self.tank.density,
            volume=result.volume_observed_m3,
            vcf=result.vcf,
            mass=result.mass_mt,
            measured=self._value("level") if self._is_converted() else None,
            measured_kind=self.input_kind if self._is_converted() else None,
            trim_entered=self._value("trim") if "trim" in self.fields else None,
        )
        if "trim" in self.fields:
            self.db.set_vessel_trim(self.tank.vessel_id, self._value("trim") or 0.0)
        snack(f"{self.tank.name}: {number(result.mass_mt, 3)} MT saved")
        self.app.back()
