"""Open menus and the tank form, and print every text that is cut off.

Run by ``test_ui_layout.py`` in a process of its own: Kivy fixes the pixel
density and the font size when it is imported. Usage::

    python tests/ui_layout_probe.py WORK_DIR

Prints one ``PROBLEM: ...`` line per defect and ``CHECKED: n`` at the end.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kivy.config import Config  # noqa: E402

DENSITY = float(os.environ["KIVY_METRICS_DENSITY"])
Config.set("graphics", "width", str(round(388 * DENSITY)))
Config.set("graphics", "height", str(round(500 * DENSITY)))

from kivy.clock import Clock  # noqa: E402
from kivy.core.window import Window  # noqa: E402
from kivy.uix.label import Label  # noqa: E402
from kivy.uix.widget import Widget  # noqa: E402
from kivymd.uix.button import MDButton, MDButtonText  # noqa: E402
from kivymd.uix.menu import MDDropdownMenu  # noqa: E402
from kivymd.uix.scrollview import MDScrollView  # noqa: E402
from kivymd.uix.textfield import MDTextField  # noqa: E402

from bunkercalc.ui.app import BunkerCalcApp  # noqa: E402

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
    if getattr(label, "is_shortened", False):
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


def check_form(where: str) -> None:
    screen = app.manager.get_screen("tank_edit")
    if app.manager.current_screen is not screen or app.manager.transition.is_active:
        problem(where, "tank_edit", "is not open")
    scroll = next(w for w in screen.walk() if isinstance(w, MDScrollView))
    for widget in list(scroll.walk(restrict=True)):
        if not shown(widget, screen):
            continue
        if isinstance(widget, MDTextField):
            check_field(where, widget, scroll)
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
    check_form("new tank")
    card = next(w for w in edit.walk() if getattr(w, "on_release", None)
                and any(getattr(c, "text", "") == edit.fuel_text for c in w.children))
    edit.choose_fuel(card)
    yield
    check_menu("fuel menu", len(app.db.fuels()) + 1)

    ids.name.focus = True
    yield
    check_form("new tank, name focused")
    ids.name.focus = False
    ids.name.text = "1P"
    ids.height.text = "154"
    yield
    check_form("new tank, filled")
    ids.mode.value = "direct"
    yield
    check_form("new direct tank")
    ids.capacity.focus = True
    yield
    check_form("new direct tank, capacity focused")
    ids.capacity.focus = False
    ids.capacity.text = "42"
    yield
    check_form("new direct tank, filled")

    tanks = {tank.mode: tank for tank in app.db.tanks(app.vessel_id)}
    for mode in ("table", "direct", "table"):
        app.home()
        yield
        app.go("tank_edit", tank_id=tanks[mode].id)
        yield
        check_form(f"existing {mode} tank")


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
