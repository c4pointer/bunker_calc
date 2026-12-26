"""Trends: fuel on board over time, consumption, and where the fuel left from."""

from __future__ import annotations

from datetime import datetime, timedelta

from kivy.properties import BooleanProperty, ColorProperty, NumericProperty, StringProperty

from ...core.report import number
from ...core.trends import Interval, Point, Trend, build_trend, grade_points
from ..chart import Mark
from ..widgets import FlowRow, PopupMenu, sync_children
from .base import BaseScreen

PERIODS = [("7", "7 d"), ("30", "30 d"), ("90", "90 d"), ("", "All")]
OTHER_COLOR = "#90A4AE"  # of a grade that was deleted or renamed
# Two lines, like the notes of the marks, so the chart does not jump.
HINT = "Tap the chart to see a value\n "


def _stamp(time: datetime) -> str:
    return time.strftime("%d %b %Y %H:%M")


class TrendsScreen(BaseScreen):
    grade = StringProperty()
    grade_text = StringProperty()
    grade_color = ColorProperty(OTHER_COLOR)
    period = StringProperty("30")
    tank_id = NumericProperty(0)  # the only tank in the first chart, 0 for all
    has_grades = BooleanProperty(False)
    has_points = BooleanProperty(False)
    has_intervals = BooleanProperty(False)
    empty_text = StringProperty()
    range_text = StringProperty()
    note_text = StringProperty()
    board_title = StringProperty()
    hint = StringProperty(HINT)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._menu = None
        self._points: dict[str, list[Point]] = {}
        self._tanks: dict[int, str] = {}
        self._fuels: dict = {}
        self._trend = Trend()

    def setup(self, tank_id: int = 0, **_params) -> None:
        self.tank_id = tank_id
        tank = self.db.tank(tank_id) if tank_id else None
        if tank is not None:
            self.grade = self.db.fuel(tank.fuel_id).code

    def refresh(self) -> None:
        app = self.app
        tanks = self.db.tanks(app.vessel_id) if app.vessel_id else []
        self._tanks = {tank.id: tank.name for tank in tanks}
        fuels = self.db.fuels()
        self._fuels = {fuel.code: fuel for fuel in fuels}
        codes = {fuel.id: fuel.code for fuel in fuels}
        readings = self.db.vessel_readings(app.vessel_id) if tanks else []
        found = grade_points(readings, {tank.id: codes[tank.fuel_id] for tank in tanks})
        order = [*self._fuels, *sorted(found.keys() - self._fuels.keys())]
        self._points = {code: found[code] for code in order if code in found}
        if not self.ids.period.options:
            self.ids.period.options = PERIODS
        self.ids.period.value = self.period
        self._show()

    # -- filters -----------------------------------------------------------

    def set_period(self, value: str) -> None:
        if value != self.period:
            self.period = value
            self._show()

    def choose_grade(self, caller) -> None:
        self._menu = PopupMenu(
            caller=caller,
            menu_width=caller.width,
            items=[
                {"text": self._grade_name(code),
                 "on_release": lambda code=code: self._pick_grade(code)}
                for code in self._points
            ],
        )
        self._menu.open()

    def _pick_grade(self, code: str) -> None:
        self._menu.dismiss()
        self.grade, self.tank_id = code, 0
        self._show()

    def toggle_tank(self, tank_id: int) -> None:
        self.tank_id = 0 if self.tank_id == tank_id else tank_id
        self._show()
        if self.tank_id:  # the chart may be far above the list
            self.ids.scroll.scroll_to(self.ids.board_card)

    def _grade_name(self, code: str) -> str:
        fuel = self._fuels.get(code)
        return f"{code}  -  {fuel.name}" if fuel else code

    # -- content -----------------------------------------------------------

    def _show(self) -> None:
        if self.grade not in self._points:
            # A tank from the history may have no readings of its grade.
            self.grade, self.tank_id = next(iter(self._points), ""), 0
        fuel = self._fuels.get(self.grade)
        self.has_grades = bool(self._points)
        self.grade_text = self._grade_name(self.grade)
        self.grade_color = fuel.color if fuel else OTHER_COLOR
        since = datetime.now() - timedelta(days=int(self.period)) if self.period else None
        trend = self._trend = build_trend(self._points.get(self.grade, []), since)
        if self.tank_id and not any(self.tank_id in item.masses for item in trend.points):
            self.tank_id = 0
        self.has_points = bool(trend.points)
        self.has_intervals = bool(trend.intervals)
        if not self._points:
            self.empty_text = "No readings yet.\nMeasure the tanks to see trends here."
        elif not trend.points:
            self.empty_text = "No readings in this period."
        elif not trend.intervals:
            self.empty_text = (
                "Only one sounding so far. Consumption is shown after the next one."
            )
        else:
            self.empty_text = ""
        ids = self.ids
        ids.board.marks = self._board_marks(trend)
        ids.usage.marks = [self._usage_mark(item) for item in trend.intervals]
        self.board_title = (
            f"{self._tanks.get(self.tank_id, 'Tank')}, MT" if self.tank_id
            else "Fuel on board, MT"
        )
        ids.consumed.value = number(trend.consumed, 1)
        ids.received.value = number(trend.received, 1)
        ids.rate.value = number(trend.rate, 2)
        if trend.points:
            self.range_text = (
                f"{_stamp(trend.points[0].time)}  -  {_stamp(trend.points[-1].time)}"
            )
        self.note_text = self._notes(trend)
        largest = max((flow.decrease for flow in trend.flows), default=0.0)
        sync_children(
            ids.flows,
            FlowRow,
            [
                dict(
                    tank_id=flow.tank_id,
                    tank_name=self._tanks.get(flow.tank_id, "?"),
                    value_text=f"{number(flow.decrease, 2)} MT",
                    note_text=(
                        f"came in: {number(flow.increase, 2)} MT"
                        if flow.increase >= 0.005 else ""
                    ),
                    ratio=flow.decrease / largest if largest else 0,
                    bar_color=self.grade_color,
                    selected=flow.tank_id == self.tank_id,
                )
                for flow in trend.flows
            ],
        )

    def _board_marks(self, trend: Trend) -> list[Mark]:
        marks = []
        for point in trend.points:
            if self.tank_id:
                if self.tank_id not in point.measured:
                    continue
                mass, solid, extra = point.masses[self.tank_id], True, ""
            else:
                mass, solid = point.mass, point.complete
                extra = "" if solid else (
                    f", {len(point.measured)} of {len(point.masses)} tanks measured"
                )
            marks.append(
                Mark(point.time, point.time, mass,
                     f"{number(mass, 2)} MT{extra}\n{_stamp(point.time)}", solid)
            )
        return marks

    @staticmethod
    def _usage_mark(item: Interval) -> Mark:
        dates = f"{item.start:%d %b %H:%M} - {item.end:%d %b %H:%M}"
        if item.rate is None:
            note = f"Received {number(item.received, 2)} MT"
        else:
            note = f"{number(item.rate, 2)} MT per day"
        if not item.complete:
            note += ", not all tanks measured"
        return Mark(item.start, item.end, item.rate, f"{note}\n{dates}", item.complete)

    @staticmethod
    def _notes(trend: Trend) -> str:
        notes = []
        if any(not point.complete for point in trend.points):
            notes.append(
                "Hollow marks: not all tanks were measured, their last known value is "
                "used. A transfer may then look like consumption."
            )
        if trend.received > 0:
            notes.append(
                "Fuel used between the soundings before and after a bunkering is not "
                "counted: only the total increase is known."
            )
        return "\n".join(notes)
