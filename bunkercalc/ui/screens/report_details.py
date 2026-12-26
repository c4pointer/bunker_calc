"""Port, voyage, date and signature of a report, asked before it is exported."""

from __future__ import annotations

import json
from datetime import datetime

from kivy.clock import Clock
from kivy.logger import Logger
from kivy.properties import BooleanProperty, StringProperty

from ...core.report_table import ReportDetails, parse_date
from ...services import files
from ..dialogs import snack
from .base import BaseScreen

KINDS = {"pdf": "PDF", "xlsx": "Excel", "csv": "CSV"}
FIELDS = ("port", "voyage", "officer", "position")
MAX_LENGTH = 80


class ReportDetailsScreen(BaseScreen):
    kind = StringProperty("pdf")
    kind_name = StringProperty("PDF")
    error = StringProperty()
    busy = BooleanProperty(False)

    def setup(self, kind: str = "pdf", **_params) -> None:
        self.kind = kind
        self.kind_name = KINDS[kind]

    @property
    def _key(self) -> str:
        return f"report_details:{self.app.vessel_id}"

    def refresh(self) -> None:
        """Offer what was entered for this vessel last time, and today's date."""
        self.error = ""
        try:
            saved = json.loads(self.db.get_setting(self._key, "{}"))
        except ValueError:
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        for name in FIELDS:
            self.ids[name].text = str(saved.get(name, ""))[:MAX_LENGTH]
        self.ids.date.text = datetime.now().strftime("%Y-%m-%d %H:%M")

    def _entered(self) -> ReportDetails:
        return ReportDetails(
            **{name: " ".join(self.ids[name].text.split())[:MAX_LENGTH] for name in FIELDS}
        )

    def create(self) -> None:
        if self.busy:
            return
        text = self.ids.date.text.strip()
        when = parse_date(text) if text else datetime.now()
        if when is None:
            self.error = "Date must look like 2026-12-31 08:00 or 31.12.2026"
            return
        self.error = ""
        details = self._entered()
        self.db.set_setting(
            self._key, json.dumps({name: getattr(details, name) for name in FIELDS})
        )
        self.busy = True  # the first PDF takes a moment on a phone

        def work(_dt) -> None:
            try:
                name, content = self.manager.get_screen("report").render(
                    self.kind, details, when
                )
                files.export_file(name, content, self.app.export_dir, snack)
            except Exception as exc:
                Logger.exception("report: export failed")
                snack(f"Export failed: {exc}")
            finally:
                self.busy = False

        Clock.schedule_once(work, 0.05)  # lets the button show that it started
