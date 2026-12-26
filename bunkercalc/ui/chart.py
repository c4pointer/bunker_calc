"""A small time chart drawn with plain lines and rectangles.

No shaders or framebuffers on purpose: they crash the OpenGL driver of some
phones, see ``compat.py``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Sequence

from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle
from kivy.metrics import dp, sp
from kivy.properties import (
    ColorProperty,
    ListProperty,
    NumericProperty,
    ObjectProperty,
    OptionProperty,
    StringProperty,
)
from kivy.uix.widget import Widget
from kivy.utils import platform

MIN_CONTRAST = 3.0  # of lines and bars against the background
MARKER = 4  # dp, radius


@dataclass(frozen=True)
class Mark:
    """A point of a line, or a bar from ``start`` to ``end``."""

    start: datetime
    end: datetime
    value: Optional[float]  # None: unknown, nothing is drawn
    note: str  # shown when the mark is selected
    solid: bool = True  # hollow marks rest on incomplete data


def nice_ticks(low: float, high: float, count: int = 4) -> list[float]:
    """Round axis values that enclose ``low`` and ``high``."""
    if high - low < 1e-9:
        pad = abs(high) * 0.05 or 1.0
        low, high = (max(0.0, low - pad) if low >= 0 else low - pad), high + pad
    rough = (high - low) / count
    power = 10.0 ** math.floor(math.log10(rough))
    step = next(power * k for k in (1, 2, 5, 10) if power * k >= rough * 0.999)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [round(number * step, 10) for number in range(first, last + 1)]


def _luminance(color: Sequence[float]) -> float:
    parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in color[:3]]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def readable(color: Sequence[float], background: Sequence[float]) -> list[float]:
    """``color`` moved towards black or white until it stands out."""
    ground = _luminance(background)
    target = 0.0 if ground > 0.18 else 1.0
    mixed = list(color[:3])
    for step in range(21):
        share = step / 20
        mixed = [c + (target - c) * share for c in color[:3]]
        light, dark = sorted((_luminance(mixed), ground), reverse=True)
        if (light + 0.05) / (dark + 0.05) >= MIN_CONTRAST:
            break
    return [*mixed, 1]


class TimeChart(Widget):
    """Marks over time with one value axis; a tap or the mouse selects one."""

    kind = OptionProperty("line", options=["line", "bars"])
    marks = ListProperty()
    selected = ObjectProperty(None, allownone=True)  # a Mark
    detail = StringProperty()  # note of the selected mark
    color = ColorProperty("#F2A33A")
    ink = ColorProperty([1, 1, 1, 1])
    grid = ColorProperty([1, 1, 1, 0.12])
    background = ColorProperty([0, 0, 0, 1])
    font_size = NumericProperty(sp(11))

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.texts: list[tuple[str, float, float, float, float]] = []
        self._plot = (0.0, 0.0, 1.0, 1.0)  # x, y, width, height
        self._span = (datetime.min, datetime.max)
        self._draw = Clock.create_trigger(self._redraw, -1)
        for name in ("pos", "size", "kind", "color", "ink", "grid", "background",
                     "font_size", "selected"):
            self.fbind(name, self._draw)
        if platform != "android":
            Window.bind(mouse_pos=self._hover)

    def on_marks(self, *_args) -> None:
        self.selected = None
        self._draw()

    def on_selected(self, *_args) -> None:
        self.detail = self.selected.note if self.selected else ""

    # -- selecting ---------------------------------------------------------

    def _nearest(self, x: float) -> Optional[Mark]:
        if not self.marks:
            return None
        if self.kind == "bars":
            for mark in self.marks:
                if self._x(mark.start) <= x <= self._x(mark.end):
                    return mark
        return min(
            self.marks,
            key=lambda mark: abs((self._x(mark.start) + self._x(mark.end)) / 2 - x),
        )

    def on_touch_down(self, touch) -> bool:
        if self.collide_point(*touch.pos) and not touch.is_mouse_scrolling:
            self.selected = self._nearest(touch.x)
        return super().on_touch_down(touch)  # the page still scrolls

    def on_touch_move(self, touch) -> bool:
        if self.collide_point(*touch.pos):
            self.selected = self._nearest(touch.x)
        return super().on_touch_move(touch)

    def _hover(self, _window, pos) -> None:
        if not self.get_root_window():
            return  # another screen is shown
        x, y = self.to_widget(*pos)
        if self.collide_point(x, y):
            self.selected = self._nearest(x)

    # -- drawing -----------------------------------------------------------

    def _x(self, time: datetime) -> float:
        first, last = self._span
        x, _, width, _ = self._plot
        return x + width * ((time - first) / (last - first))

    def _text(self, text: str) -> CoreLabel:
        label = CoreLabel(text=text, font_size=self.font_size)
        label.refresh()
        return label

    def _put(self, label: CoreLabel, x: float, y: float) -> None:
        width, height = label.texture.size
        Color(*self.ink)
        Rectangle(texture=label.texture, pos=(round(x), round(y)), size=(width, height))
        self.texts.append((label.text, x, y, width, height))

    def _time_labels(self) -> list[tuple[datetime, CoreLabel]]:
        """As many evenly spaced dates as fit without touching."""
        first, last = self._span
        span = last - first
        pattern = (
            "%d %b %H:%M" if span < timedelta(days=3)
            else "%d %b" if span < timedelta(days=300)
            else "%b %Y"
        )
        for count in (5, 4, 3, 2):
            times = [first + span * (i / (count - 1)) for i in range(count)]
            labels = [self._text(time.strftime(pattern)) for time in times]
            names = [label.text for label in labels]
            widest = max(label.texture.width for label in labels)
            if len(set(names)) == count and widest * 1.3 * count <= self._plot[2]:
                return list(zip(times, labels))
        return [(first, self._text(first.strftime(pattern)))]

    def _redraw(self, *_args) -> None:
        self.canvas.clear()
        self.texts = []
        values = [mark.value for mark in self.marks if mark.value is not None]
        if not self.marks or self.width < dp(80) or self.height < dp(60):
            return
        low, high = (min(values), max(values)) if values else (0.0, 1.0)
        ticks = nice_ticks(0.0 if self.kind == "bars" else low, high)
        decimals = max(0, -math.floor(math.log10(ticks[1] - ticks[0]) + 1e-9))
        names = [self._text(f"{tick:.{decimals}f}") for tick in ticks]
        line_height = names[0].texture.height
        left = max(name.texture.width for name in names) + dp(8)
        bottom = 1.5 * line_height + dp(4)  # half a value label hangs below
        side = dp(MARKER + 2)
        self._plot = (
            self.x + left + side, self.y + bottom,
            self.width - left - 2 * side, self.height - bottom - line_height / 2 - dp(2),
        )
        first, last = self.marks[0].start, self.marks[-1].end
        if first == last:  # a single point sits in the middle
            first, last = first - timedelta(hours=12), last + timedelta(hours=12)
        self._span = (first, last)
        x, y, width, height = self._plot

        def level(value: float) -> float:
            return y + height * (value - ticks[0]) / (ticks[-1] - ticks[0])

        with self.canvas:
            for tick, name in zip(ticks, names):
                Color(*self.grid)
                Line(points=[x - side, level(tick), x + width + side, level(tick)], width=1)
                self._put(name, self.x + left - dp(8) - name.texture.width,
                          level(tick) - line_height / 2)
            for time, name in self._time_labels():
                centre = self._x(time) - name.texture.width / 2
                self._put(name, max(self.x, min(centre, self.right - name.texture.width)),
                          self.y)
            shade = readable(self.color, self.background)
            if self.kind == "bars":
                self._bars(level, shade)
            else:
                self._line(level, shade)

    def _bars(self, level, shade: list[float]) -> None:
        ground = level(0)
        for mark in self.marks:
            if mark.value is None:
                continue
            left, right = self._x(mark.start) + dp(1), self._x(mark.end) - dp(1)
            width = max(dp(1), right - left)
            height = max(dp(2), level(mark.value) - ground)
            faded = self.selected is not None and mark is not self.selected
            Color(*shade[:3], 0.45 if faded else 1)
            if mark.solid or width < dp(6):
                Rectangle(pos=(left, ground), size=(width, height))
            else:
                Line(rectangle=(left + dp(1), ground, width - dp(2), height), width=dp(1))

    def _line(self, level, shade: list[float]) -> None:
        marks = [mark for mark in self.marks if mark.value is not None]
        spots = [(self._x(mark.start), level(mark.value)) for mark in marks]
        if self.selected in marks:
            x = spots[marks.index(self.selected)][0]
            Color(*self.ink[:3], 0.5)
            Line(points=[x, self._plot[1], x, self._plot[1] + self._plot[3]], width=1)
        Color(*shade)
        if len(spots) > 1:
            Line(points=[c for spot in spots for c in spot], width=dp(1), joint="round")
        crowded = len(spots) * dp(3 * MARKER) > self._plot[2]
        for mark, (x, y) in zip(marks, spots):
            if crowded and mark.solid and mark is not self.selected:
                continue
            radius = dp(MARKER + (2 if mark is self.selected else 0))
            Color(*self.background)
            Ellipse(pos=(x - radius - dp(1), y - radius - dp(1)),
                    size=(2 * radius + dp(2),) * 2)
            Color(*shade)
            Ellipse(pos=(x - radius, y - radius), size=(2 * radius,) * 2)
            if not mark.solid:
                inner = radius - dp(1.5)
                Color(*self.background)
                Ellipse(pos=(x - inner, y - inner), size=(2 * inner,) * 2)
