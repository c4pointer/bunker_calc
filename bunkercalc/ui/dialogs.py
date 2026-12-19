"""Small dialog helpers shared by all screens."""

from __future__ import annotations

from typing import Callable, Optional, Sequence

from kivy.metrics import dp
from kivy.uix.widget import Widget
from kivymd.app import MDApp
from kivymd.uix.button import MDButton, MDButtonText
from kivymd.uix.dialog import (
    MDDialog,
    MDDialogButtonContainer,
    MDDialogContentContainer,
    MDDialogHeadlineText,
    MDDialogSupportingText,
)
from kivymd.uix.label import MDLabel
from kivymd.uix.snackbar import MDSnackbar, MDSnackbarText
from kivymd.uix.textfield import MDTextField, MDTextFieldHintText

_NUMERIC = set("0123456789.,-")


def numeric_filter(text: str, _from_undo: bool) -> str:
    return "".join(char for char in text if char in _NUMERIC)


def parse_float(text: str) -> Optional[float]:
    """Parse user input, accepting a decimal comma; ``None`` if not a number."""
    try:
        value = float(str(text).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    return value if value == value and abs(value) != float("inf") else None


def snack(text: str) -> None:
    if not text:
        return
    MDSnackbar(
        MDSnackbarText(text=text),
        y=dp(24),
        pos_hint={"center_x": 0.5},
        size_hint_x=0.92,
    ).open()


def _button(text: str, on_release: Callable, style: str = "text") -> MDButton:
    button = MDButton(MDButtonText(text=text), style=style)
    button.bind(on_release=on_release)
    return button


def message(title: str, text: str, on_close: Optional[Callable] = None) -> MDDialog:
    def close(*_args) -> None:
        dialog.dismiss()
        if on_close:
            on_close()

    dialog = MDDialog(
        MDDialogHeadlineText(text=title),
        MDDialogSupportingText(text=text),
        MDDialogButtonContainer(Widget(), _button("OK", close), spacing="8dp"),
    )
    dialog.open()
    return dialog


def confirm(
    title: str,
    text: str,
    on_yes: Callable[[], None],
    yes: str = "Delete",
    no: str = "Cancel",
) -> MDDialog:
    def accept(*_args) -> None:
        dialog.dismiss()
        on_yes()

    dialog = MDDialog(
        MDDialogHeadlineText(text=title),
        MDDialogSupportingText(text=text),
        MDDialogButtonContainer(
            Widget(),
            _button(no, lambda *_: dialog.dismiss()),
            _button(yes, accept, style="filled"),
            spacing="8dp",
        ),
    )
    dialog.open()
    return dialog


def form(
    title: str,
    fields: Sequence[dict],
    on_ok: Callable[[dict], Optional[str]],
    ok: str = "Save",
    text: str = "",
    extra: Optional[tuple[str, Callable[[], None]]] = None,
) -> MDDialog:
    """Dialog with text fields.

    Every field is a dict with ``key`` and ``label`` and optionally ``text``
    and ``numeric``. ``on_ok`` receives ``{key: text}`` and returns an error
    message to keep the dialog open, or ``None`` to close it. ``extra`` adds a
    third button, for example ("Delete", callback).
    """
    inputs: dict[str, MDTextField] = {}
    widgets = []
    for spec in fields:
        field = MDTextField(
            MDTextFieldHintText(text=spec["label"]),
            mode="outlined",
            text=str(spec.get("text", "")),
            multiline=False,
        )
        if spec.get("numeric"):
            field.input_filter = numeric_filter
        inputs[spec["key"]] = field
        widgets.append(field)
    error = MDLabel(
        text="",
        adaptive_height=True,
        theme_text_color="Custom",
        text_color=MDApp.get_running_app().theme_cls.errorColor,
        font_style="Body",
        role="small",
    )
    widgets.append(error)

    def accept(*_args) -> None:
        problem = on_ok({key: field.text for key, field in inputs.items()})
        if problem:
            error.text = problem
        else:
            dialog.dismiss()

    def run_extra(*_args) -> None:
        dialog.dismiss()
        extra[1]()

    buttons = [Widget()]
    if extra:
        buttons.append(_button(extra[0], run_extra))
    buttons += [
        _button("Cancel", lambda *_: dialog.dismiss()),
        _button(ok, accept, style="filled"),
    ]
    parts = [MDDialogHeadlineText(text=title)]
    if text:
        parts.append(MDDialogSupportingText(text=text))
    parts += [
        MDDialogContentContainer(*widgets, orientation="vertical", spacing="12dp"),
        MDDialogButtonContainer(*buttons, spacing="8dp"),
    ]
    dialog = MDDialog(*parts)
    dialog.open()
    return dialog
