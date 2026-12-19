"""Home screen: fuel totals and the tank list of the selected vessel."""

from __future__ import annotations

from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivymd.uix.menu import MDDropdownMenu

from ...core.models import MODE_DIRECT
from ...core.report import number, short_time, trimmed
from ..dialogs import confirm
from ..widgets import TankCard, TotalRow
from .base import BaseScreen


def _sync(box, widget_class, items: list[dict]) -> None:
    """Show one widget per item, reusing the widgets already in the box.

    Building a KivyMD card is slow (hundreds of milliseconds for a full tank
    list on a phone), while updating its properties is almost free.
    """
    widgets = list(reversed(box.children))  # children are stored last-first
    for widget in widgets[len(items):]:
        box.remove_widget(widget)
    for widget, values in zip(widgets, items):
        for name, value in values.items():
            setattr(widget, name, value)
    for values in items[len(widgets):]:
        box.add_widget(widget_class(**values))


class HomeScreen(BaseScreen):
    has_vessel = BooleanProperty(False)
    has_tanks = BooleanProperty(False)
    empty_text = StringProperty()
    list_title = StringProperty("Tanks")
    fuel_filter = NumericProperty(0)  # id of the only fuel shown, 0 for all

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._vessel_id = 0
        self._menu = None

    def refresh(self) -> None:
        app = self.app
        self.has_vessel = bool(app.vessel_id)
        if app.vessel_id != self._vessel_id:
            self._vessel_id, self.fuel_filter = app.vessel_id, 0
        totals_box = self.ids.totals
        tank_box = self.ids.tank_list
        if not self.has_vessel:
            _sync(totals_box, TotalRow, [])
            _sync(tank_box, TankCard, [])
            self.has_tanks = False
            self.empty_text = "No vessel yet.\nAdd one or import a vessel file."
            return

        statuses = self.db.overview(app.vessel_id)
        self.has_tanks = bool(statuses)
        self.empty_text = "" if statuses else "This vessel has no tanks yet."
        chosen = next((s.fuel for s in statuses if s.fuel.id == self.fuel_filter), None)
        if chosen is None:  # the last tank with this fuel is gone
            self.fuel_filter = 0
        self.list_title = f"Tanks: {chosen.code} only" if chosen else "Tanks"
        _sync(
            totals_box,
            TotalRow,
            [
                dict(
                    fuel_id=total.fuel.id,
                    selected=total.fuel.id == self.fuel_filter,
                    dimmed=self.fuel_filter not in (0, total.fuel.id),
                    fuel_code=total.fuel.code,
                    fuel_color=total.fuel.color,
                    mass_text=f"{number(total.mass, 2)} MT",
                    volume_text=f"{number(total.volume, 2)} m³",
                    note_text=f"{total.tanks_measured} of {total.tanks_total}\ntanks",
                )
                for total in self.db.totals(app.vessel_id)
            ],
        )
        cards = []
        for status in statuses:
            if self.fuel_filter not in (0, status.fuel.id):
                continue
            reading = status.reading
            if reading is None:
                detail = f"Not measured yet  ·  {status.tank.density:.4f}"
                mass = "-"
                volume = (
                    f"max {trimmed(status.capacity, 0)} m³" if status.capacity else " "
                )
            else:
                parts = []
                if status.tank.mode != MODE_DIRECT and reading.level is not None:
                    parts.append(f"{trimmed(reading.level, 2)} cm")
                parts.append(f"{trimmed(reading.temperature, 1)} °C")
                parts.append(f"{reading.density:.4f}")
                if abs(reading.density - status.tank.density) >= 5e-5:
                    parts[-1] += f" (now {status.tank.density:.4f})"
                parts.append(short_time(reading.taken_at))
                detail = "  ·  ".join(part for part in parts if part)
                mass = f"{number(reading.mass, 2)} MT"
                volume = f"{number(reading.volume, 2)} m³"
            ratio = status.fill_ratio
            cards.append(
                dict(
                    tank_id=status.tank.id,
                    tank_name=status.tank.name,
                    fuel_code=status.fuel.code,
                    fuel_color=status.fuel.color,
                    mass_text=mass,
                    volume_text=volume,
                    detail_text=detail,
                    fill_ratio=-1 if ratio is None else ratio,
                )
            )
        _sync(tank_box, TankCard, cards)

    def toggle_filter(self, fuel_id: int) -> None:
        """Show only the tanks with this fuel, or all of them again."""
        self.fuel_filter = 0 if self.fuel_filter == fuel_id else fuel_id
        self.refresh()

    # -- adding things -----------------------------------------------------

    def open_add_menu(self, caller) -> None:
        actions = [("New vessel", self.add_vessel)]
        if self.app.vessel_id:
            actions = [
                ("New tank", self.add_tank),
                ("New fuel or oil", self.add_fuel),
                *actions,
            ]
        self._menu = MDDropdownMenu(
            caller=caller,
            items=[
                {"text": text, "on_release": lambda action=action: self._run(action)}
                for text, action in actions
            ],
        )
        self._menu.open()

    def _run(self, action) -> None:
        self._menu.dismiss()
        action()

    def add_tank(self) -> None:
        self.app.go("tank_edit", tank_id=0, fuel_id=self.fuel_filter)

    def add_vessel(self) -> None:
        self.manager.get_screen("vessels").new_vessel()

    def add_fuel(self) -> None:
        """A fuel shows up in the totals with its first tank, so offer one."""

        def saved(fuel_id: int) -> None:
            fuel = self.db.fuel(fuel_id)
            confirm(
                f"{fuel.code} is added",
                "Add a tank with it now?",
                lambda: self.app.go("tank_edit", tank_id=0, fuel_id=fuel_id),
                yes="Add tank",
                no="Later",
            )

        self.manager.get_screen("settings").edit_fuel(0, saved)
