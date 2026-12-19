"""Bunker report as plain text, ready to share."""

from __future__ import annotations

from kivy.properties import StringProperty

from ...core.report import build_report
from ...services import files
from ..dialogs import snack
from .base import BaseScreen


class ReportScreen(BaseScreen):
    text = StringProperty()

    def refresh(self) -> None:
        app = self.app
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
