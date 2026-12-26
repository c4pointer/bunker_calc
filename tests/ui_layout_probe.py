"""Open menus, the tank form and the trends, and print every text cut off.

Run by ``test_ui_layout.py`` in a process of its own: Kivy fixes the pixel
density and the font size when it is imported. Usage::

    python tests/ui_layout_probe.py WORK_DIR

Prints one ``PROBLEM: ...`` line per defect and ``CHECKED: n`` at the end.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kivy.config import Config  # noqa: E402

DENSITY = float(os.environ["KIVY_METRICS_DENSITY"])
SIZE = tuple(int(side) for side in os.environ.get("PROBE_SIZE", "388x500").split("x"))  # dp
Config.set("graphics", "width", str(round(SIZE[0] * DENSITY)))
Config.set("graphics", "height", str(round(SIZE[1] * DENSITY)))

from kivy.clock import Clock  # noqa: E402
from kivy.core.window import Window  # noqa: E402
from kivy.uix.label import Label  # noqa: E402
from kivy.uix.widget import Widget  # noqa: E402
from kivymd.uix.button import MDButton, MDButtonText  # noqa: E402
from kivymd.uix.menu import MDDropdownMenu  # noqa: E402
from kivymd.uix.scrollview import MDScrollView  # noqa: E402
from kivymd.uix.textfield import MDTextField  # noqa: E402

from bunkercalc.services import updater  # noqa: E402
from bunkercalc.ui.app import BunkerCalcApp  # noqa: E402
from bunkercalc.ui.chart import TimeChart  # noqa: E402

# Every start checks for updates, and GitHub allows only 60 checks an hour.
updater.check = lambda *_args, **_kwargs: None

SETTLE = 0.6  # seconds; longer than the slide and label animations
SLACK = 1.5  # pixels lost to rounding

app = BunkerCalcApp(db_path=str(Path(sys.argv[1]) / "layout.db"))
checked: list[str] = []


def problem(where: str, text: str, what: str) -> None:
    print(f"PROBLEM: {where}: {text!r} {what}", flush=True)


def shown(widget: Widget, root: Widget) -> bool:
    while widget is not root:
        if widget.opacity == 0:
            return False
        widget = widget.parent
    return True


def check_label(where: str, label: Label) -> None:
    checked.append(label.text)
    left, _ = label.to_window(label.x, label.y)
    right, _ = label.to_window(label.right, label.y)
    if left < -SLACK or right > Window.width + SLACK:
        problem(where, label.text, f"is off the screen: {left:.0f}..{right:.0f}")
    if label.texture_size[0] > label.width + SLACK:
        problem(where, label.text, "is wider than its place")
    # The cards of the home screen may shorten the details of a reading.
    if getattr(label, "is_shortened", False) and not where.startswith("home"):
        problem(where, label.text, "is shortened")


def check_field(where: str, field: MDTextField, scroll: MDScrollView) -> None:
    """The label of a text field is painted by the field, not a widget."""
    text = field._hint_text_label.text
    checked.append(text)
    hint = field.canvas.after.get_group("hint-text-rectangle")[0]
    (x, y), (width, height) = hint.pos, hint.size
    if x < field.x - SLACK or x + width > field.right + SLACK:
        problem(where, text, "sticks out of its field sideways")
    if field.text or field.focus:  # the label sits on the upper border
        if not y < field.top < y + height:
            problem(where, text, "is not on the border of its field")
    elif y < field.y - SLACK or y + height > field.top + SLACK:
        problem(where, text, "is not inside its empty field")
    _, top = field.to_window(x, y + height)
    _, limit = scroll.to_window(scroll.x, scroll.top)
    if scroll.scroll_y >= 1 and top > limit + SLACK:
        problem(where, text, f"is cut by the top bar, {top - limit:.0f} px")


def check_chart(where: str, chart: TimeChart) -> None:
    """Axis labels are painted by the chart and must not touch each other."""
    if chart.marks and not chart.texts:
        problem(where, chart.kind, "chart has no labels")
    for number, (text, x, y, width, height) in enumerate(chart.texts):
        checked.append(text)
        if (x < chart.x - SLACK or x + width > chart.right + SLACK
                or y < chart.y - SLACK or y + height > chart.top + SLACK):
            problem(where, text, "is outside of the chart")
        for other, x2, y2, width2, height2 in chart.texts[:number]:
            if (x < x2 + width2 and x2 < x + width
                    and y + SLACK < y2 + height2 and y2 + SLACK < y + height):
                problem(where, text, f"covers {other!r}")


def check_overlap(where: str, keypad: Widget) -> None:
    """The keypad must be on the screen and beside or below everything else."""
    keypad = keypad.__self__  # ids hold weak proxies
    left, bottom = keypad.to_window(*keypad.pos)
    if left < 0 or bottom < 0 or left + keypad.width > Window.width + SLACK:
        problem(where, "keypad", "is off the screen")
    if min(key.height for key in keypad.children) < 30:
        problem(where, "keypad", "has flat keys")
    for other in keypad.parent.children:
        if other is keypad:
            continue
        if other.right > keypad.x + SLACK and other.y < keypad.top - SLACK:
            problem(where, "keypad", "covers the result")


def check_page(where: str, name: str = "tank_edit") -> None:
    screen = app.manager.get_screen(name)
    if app.manager.current_screen is not screen or app.manager.transition.is_active:
        problem(where, name, "is not open")
    scroll = next((w for w in screen.walk() if isinstance(w, MDScrollView)), None)
    for widget in list((scroll or screen).walk(restrict=True)):
        if not shown(widget, screen):
            continue
        if isinstance(widget, MDTextField):
            check_field(where, widget, scroll)
        elif isinstance(widget, TimeChart):
            check_chart(where, widget)
        elif isinstance(widget, Label) and widget.text:
            check_label(where, widget)


def check_menu(where: str, expected: int) -> None:
    menus = [w for w in Window.children if isinstance(w, MDDropdownMenu)]
    if len(menus) != 1:
        problem(where, "menu", f"is open {len(menus)} times")
        return
    menu = menus[0]
    labels = [w for w in menu.walk() if isinstance(w, Label) and w.text]
    if len(labels) != expected:
        problem(where, "menu", f"has {len(labels)} items, not {expected}")
    if menu.y < -SLACK or menu.top > Window.height + SLACK:
        problem(where, "menu", "is off the screen vertically")
    for label in labels:
        check_label(where, label)
    menu.dismiss()


def steps() -> Iterator[None]:
    """Every ``yield`` lets the layout and the animations settle."""
    home, edit = app.manager.get_screen("home"), app.manager.get_screen("tank_edit")
    ids = edit.ids
    yield
    add = next(
        button for button in home.walk() if isinstance(button, MDButton)
        and any(isinstance(w, MDButtonText) and w.text == "Add" for w in button.walk())
    )
    add.dispatch("on_release")
    yield
    check_menu("add menu", 3)

    app.go("vessels")
    yield
    vessels = app.manager.get_screen("vessels")
    vessels.open_menu(vessels.ids.rows.children[-1])
    yield
    check_menu("vessel menu", 3)
    app.home()
    yield

    home.add_tank()
    yield
    check_page("new tank")
    card = next(w for w in edit.walk() if getattr(w, "on_release", None)
                and any(getattr(c, "text", "") == edit.fuel_text for c in w.children))
    edit.choose_fuel(card)
    yield
    check_menu("fuel menu", len(app.db.fuels()) + 1)

    ids.name.focus = True
    yield
    check_page("new tank, name focused")
    ids.name.focus = False
    ids.name.text = "1P"
    ids.height.text = "154"
    yield
    check_page("new tank, filled")
    ids.mode.value = "direct"
    yield
    check_page("new direct tank")
    ids.capacity.focus = True
    yield
    check_page("new direct tank, capacity focused")
    ids.capacity.focus = False
    ids.capacity.text = "42"
    yield
    check_page("new direct tank, filled")

    tanks = {tank.mode: tank for tank in app.db.tanks(app.vessel_id)}
    for mode in ("table", "direct", "table"):
        app.home()
        yield
        app.go("tank_edit", tank_id=tanks[mode].id)
        yield
        check_page(f"existing {mode} tank")

    app.home()
    yield
    app.go("trends")
    yield
    check_page("trends without readings", "trends")
    trends = app.manager.get_screen("trends")
    heavy = [tank for tank in app.db.tanks(app.vessel_id) if tank.mode == "table"][:3]
    for days_ago in range(120, 0, -1):
        when = (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")
        for number, tank in enumerate(heavy[: 2 + (days_ago % 5 > 0)]):
            mass = 1000.0 * number + 12.5 * (days_ago % 60)
            app.db.add_reading(tank.id, 1, 0, 45, 0.95, mass, 1, mass, taken_at=when)
    for period in ("7", "30", "90", ""):
        trends.period = period
        trends.refresh()
        yield
        check_page(f"trends, period {period or 'all'}", "trends")
    trends.ids.board.selected = next(m for m in trends.ids.board.marks if not m.solid)
    trends.ids.usage.selected = trends.ids.usage.marks[-1]
    yield
    check_page("trends, marks selected", "trends")

    if DENSITY > 1 or os.environ.get("KIVY_METRICS_FONTSCALE", "1.0") != "1.0":
        return  # these are phones, their window is not resized
    first = app.wide
    for width, height in ((1200, 800), (899, 700), (900, 600), (400, 600), (1900, 1000)):
        Window.size = width, height
        yield
        if app.wide is not (width >= 900):
            problem(f"{width} px", "layout", f"wide is {app.wide}, first {first}")
        check_page(f"trends, {width} px", "trends")
        app.home()
        yield
        check_page(f"home, {width} px", "home")
        app.open_tank(heavy[0].id)
        yield
        check_page(f"tank, {width} px", "tank")
        check_overlap(f"tank, {width} px", app.manager.get_screen("tank").ids.keypad)
        app.home()
        yield
        app.go("trends")
        yield


def main() -> None:
    run = steps()
    failure: list[BaseException] = []

    def advance(_dt: float) -> None:
        try:
            next(run)
        except StopIteration:
            app.stop()
        except BaseException as exc:  # Kivy must not swallow or outlive it
            failure.append(exc)
            app.stop()
        else:
            Clock.schedule_once(advance, SETTLE)

    Clock.schedule_once(advance, 1)
    app.run()
    if failure:
        raise failure[0]
    print(f"CHECKED: {len(checked)}", flush=True)


if __name__ == "__main__":
    main()
