"""Reusable widgets. Their layout lives in ``kv/widgets.kv``."""

from __future__ import annotations

from kivy.core.window import Window
from kivy.metrics import dp
from kivy.properties import (
    BooleanProperty,
    ColorProperty,
    ListProperty,
    NumericProperty,
    ObjectProperty,
    StringProperty,
)
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.widget import Widget
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.card import MDCard
from kivymd.uix.label import MDLabel
from kivymd.uix.menu import MDDropdownMenu


def sync_children(box, widget_class, items: list[dict]) -> None:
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


class PopupMenu(MDDropdownMenu):
    """Drop-down menu that always stays inside the window.

    ``MDDropdownMenu`` of KivyMD 2.0.0 chooses its side while it is still
    100 px wide and grows to 240 dp afterwards, so on a phone a menu opened
    near the right edge ran off the screen.
    """

    def __init__(self, menu_width: float = 0, **kwargs):
        self._menu_width = menu_width or dp(240)
        super().__init__(**kwargs)

    def adjust_width(self) -> None:
        self.width = min(self._menu_width, Window.width - 2 * self.border_margin)

    def set_menu_pos(self, *args) -> None:
        super().set_menu_pos(*args)
        rightmost = Window.width - self.width - self.border_margin
        centred = self._start_coords[0] - self.width / 2  # on the caller
        self.x = max(self.border_margin, min(centred, rightmost))


class FuelBadge(MDLabel):
    """Small coloured tag with a fuel grade code."""

    badge_color = ColorProperty("#F2A33A")


class FillBar(Widget):
    """Thin bar showing how full a tank is; ``ratio`` < 0 hides the fill."""

    ratio = NumericProperty(-1)
    bar_color = ColorProperty("#F2A33A")
    track_color = ColorProperty([1, 1, 1, 0.12])


class OptionalLabel(MDLabel):
    """Label that takes no room while its text is empty."""


class SectionTitle(MDLabel):
    pass


class TankCard(MDCard):
    tank_id = NumericProperty(0)
    tank_name = StringProperty()
    fuel_code = StringProperty()
    fuel_color = ColorProperty("#F2A33A")
    mass_text = StringProperty()
    volume_text = StringProperty()
    detail_text = StringProperty()
    fill_ratio = NumericProperty(-1)


class TotalRow(ButtonBehavior, MDBoxLayout):
    """Amount of one fuel; a tap shows only the tanks with it."""

    fuel_id = NumericProperty(0)
    selected = BooleanProperty(False)
    dimmed = BooleanProperty(False)
    fuel_code = StringProperty()
    fuel_color = ColorProperty("#F2A33A")
    mass_text = StringProperty()
    volume_text = StringProperty()
    note_text = StringProperty()


class StatTile(MDBoxLayout):
    """A number with a caption."""

    caption = StringProperty()
    value = StringProperty()


class FlowRow(ButtonBehavior, MDBoxLayout):
    """How much fuel left one tank; a tap selects the tank."""

    tank_id = NumericProperty(0)
    tank_name = StringProperty()
    value_text = StringProperty()
    note_text = StringProperty()
    ratio = NumericProperty(-1)
    bar_color = ColorProperty("#F2A33A")
    selected = BooleanProperty(False)


class ValueField(ButtonBehavior, MDBoxLayout):
    """Read-only field filled from the on-screen keypad."""

    key = StringProperty()
    label = StringProperty()
    unit = StringProperty()
    text = StringProperty()
    placeholder = StringProperty()
    icon = StringProperty()
    active = BooleanProperty(False)
    invalid = BooleanProperty(False)


class KeyButton(MDCard):
    """One key of the on-screen keypad."""

    key = StringProperty()
    text = StringProperty()
    icon = StringProperty()
    accent = BooleanProperty(False)


class Choice(ButtonBehavior, MDBoxLayout):
    value = StringProperty()
    text = StringProperty()
    selected = BooleanProperty(False)


class ChoiceRow(MDBoxLayout):
    """Segmented selector: ``options`` is a list of ``(value, label)``."""

    options = ListProperty()
    value = StringProperty()

    def on_options(self, *_args) -> None:
        self.clear_widgets()
        for value, label in self.options:
            item = Choice(value=value, text=label, selected=value == self.value)
            item.bind(on_release=lambda widget: setattr(self, "value", widget.value))
            self.add_widget(item)

    def on_value(self, *_args) -> None:
        for item in self.children:
            item.selected = item.value == self.value


class InfoRow(ButtonBehavior, MDBoxLayout):
    """List row with a headline, a supporting line and an optional icon."""

    headline = StringProperty()
    supporting = StringProperty()
    icon = StringProperty()
    trailing_icon = StringProperty()
    badge = StringProperty()
    badge_color = ColorProperty("#F2A33A")
    payload = ObjectProperty(None, allownone=True)

    __events__ = ("on_trailing",)

    def on_trailing(self, *_args) -> None:
        pass
