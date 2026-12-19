"""Bunker report as plain text, ready to share."""

from __future__ import annotations

from kivy.properties import StringProperty

from ...core.report import build_report
from ...services import files
from ..dialogs import snack
from .base import BaseScreen


class ReportScreen(BaseScreen):
    text = StringProperty()
    title = StringProperty("Bunker report")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.crash = ""

    def setup(self, crash: str = "", **_params) -> None:
        """Show a crash report of the previous run instead when it is given."""
        self.crash = crash
        self.title = "Crash report" if crash else "Bunker report"

    def refresh(self) -> None:
        app = self.app
        if self.crash:
            self.text = (
                "BunkerCalc closed unexpectedly last time. Please send a "
                f"screenshot of this page to the developer.\n\n{self.crash}"
            )
            return
        if not app.vessel_id:
            self.text = "No vessel selected."
            return
        self.text = build_report(
            app.vessel_name,
            self.db.overview(app.vessel_id),
            self.db.totals(app.vessel_id),
        )

    def share(self) -> None:
        try:
            snack(files.share_text(self.text))
        except Exception as exc:
            snack(f"Sharing failed: {exc}")

    def copy(self) -> None:
        snack(files.copy_text(self.text))
