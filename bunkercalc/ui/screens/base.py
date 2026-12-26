"""Base class of all screens."""

from __future__ import annotations

from typing import Optional

from kivymd.app import MDApp
from kivymd.uix.screen import MDScreen


class BaseScreen(MDScreen):
    """A screen that reloads its data every time it is shown."""

    @property
    def app(self):
        return MDApp.get_running_app()

    @property
    def db(self):
        return self.app.db

    def setup(self, **_params) -> None:
        """Receive navigation parameters before the screen is shown."""

    def refresh(self) -> None:
        """Reload the data shown by the screen."""

    def commit(self) -> None:
        """Store edits that need no confirmation; called before leaving."""

    def key_pressed(self, key: int, codepoint: Optional[str], modifiers) -> bool:
        """React to a physical keyboard; returns whether the key was used."""
        return False

    def on_pre_enter(self, *_args) -> None:
        self.refresh()
