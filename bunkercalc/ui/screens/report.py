"""Bunker report: text on the screen, PDF, Excel and CSV files to share."""

from __future__ import annotations

import re

from kivy import kivy_data_dir
from kivy.clock import Clock
from kivy.logger import Logger
from kivy.properties import BooleanProperty, StringProperty

from ...core.report import build_report
from ...core.report_table import make_report
from ...data import report_export
from ...services import files
from ..dialogs import snack
from .base import BaseScreen


class ReportScreen(BaseScreen):
    text = StringProperty()
    title = StringProperty("Bunker report")
    can_export = BooleanProperty(False)
    busy = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.crash = ""

    def setup(self, crash: str = "", **_params) -> None:
        """Show a crash report of the previous run instead when it is given."""
        self.crash = crash
        self.title = "Crash report" if crash else "Bunker report"

    def refresh(self) -> None:
        app = self.app
        self.can_export = False
        if self.crash:
            self.text = (
                "BunkerCalc closed unexpectedly last time. Please send a "
                f"screenshot of this page to the developer.\n\n{self.crash}"
            )
            return
        if not app.vessel_id:
            self.text = "No vessel selected."
            return
        statuses = self.db.overview(app.vessel_id)
        self.can_export = bool(statuses)
        self.text = build_report(
            app.vessel_name, statuses, self.db.totals(app.vessel_id)
        )

    # -- files -------------------------------------------------------------

    def render(self, kind: str) -> tuple[str, bytes]:
        """File name and content of the report; ``kind`` is pdf, xlsx or csv."""
        report = make_report(self.app.vessel_name, self.db.overview(self.app.vessel_id))
        if kind == "pdf":
            content = report_export.to_pdf(report, f"{kivy_data_dir}/fonts")
        elif kind == "xlsx":
            content = report_export.to_xlsx(report)
        else:
            content = report_export.to_csv(report)
        name = re.sub(r"[^\w.-]+", "_", report.vessel).strip("_") or "vessel"
        return f"{name}_bunker_report_{report.when:%Y-%m-%d_%H%M}.{kind}", content

    def export(self, kind: str) -> None:
        if self.busy:
            return
        self.busy = True  # the first PDF takes a moment on a phone

        def work(_dt) -> None:
            try:
                name, content = self.render(kind)
                snack(files.export_file(name, content, self.app.export_dir))
            except Exception as exc:
                Logger.exception("report: export failed")
                snack(f"Export failed: {exc}")
            finally:
                self.busy = False

        Clock.schedule_once(work, 0.05)  # lets the buttons show that it started

    def share(self) -> None:
        try:
            snack(files.share_text(self.text))
        except Exception as exc:
            snack(f"Sharing failed: {exc}")

    def copy(self) -> None:
        snack(files.copy_text(self.text))
