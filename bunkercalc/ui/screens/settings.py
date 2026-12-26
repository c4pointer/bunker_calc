"""Settings: theme, fuel grades and application updates."""

from __future__ import annotations

import os
import threading
import webbrowser
from datetime import date
from typing import Optional

from kivy.clock import Clock
from kivy.logger import Logger
from kivy.properties import BooleanProperty, StringProperty

from ...core.vcf import PRODUCT_FUEL, PRODUCT_LUBE
from ...data.db import StorageError
from ...services import updater
from ...services.files import IS_ANDROID
from ..dialogs import confirm, form, message, parse_float, snack
from ..widgets import InfoRow
from .base import BaseScreen

NEW_FUEL_COLORS = ("#81C784", "#BA68C8", "#FF8A65", "#90A4AE", "#DCE775", "#4DB6AC")


class SettingsScreen(BaseScreen):
    update_status = StringProperty()
    busy = BooleanProperty(False)
    auto_check = BooleanProperty(True)
    prereleases = BooleanProperty(False)

    def __init__(self, **kwargs):
        # The switches report every change of their state, including the ones
        # made while the screen is built or reloaded; only user taps may be
        # written back to the settings.
        self._loaded = False
        super().__init__(**kwargs)

    def refresh(self) -> None:
        ids = self.ids
        self._loaded = False
        ids.theme.options = [("Dark", "Dark"), ("Light", "Light")]
        ids.theme.value = self.app.theme_cls.theme_style
        self.auto_check = self.db.get_setting("update_auto", "1") == "1"
        self.prereleases = self.db.get_setting("update_prereleases", "0") == "1"
        self._loaded = True
        box = ids.fuels
        box.clear_widgets()
        for fuel in self.db.fuels():
            row = InfoRow(
                headline=fuel.name,
                supporting=(
                    f"{'Lube oil' if fuel.product == PRODUCT_LUBE else 'Fuel'}  ·  "
                    f"default density {fuel.density:.4f} kg/l"
                ),
                badge=fuel.code,
                badge_color=fuel.color,
                trailing_icon="pencil-outline",
                payload=fuel.id,
            )
            row.bind(
                on_release=lambda widget: self.edit_fuel(widget.payload),
                on_trailing=lambda widget: self.edit_fuel(widget.payload),
            )
            box.add_widget(row)

    def set_theme(self, style: str) -> None:
        if self._loaded and style and style != self.app.theme_cls.theme_style:
            self.app.set_theme(style)

    def set_flag(self, key: str, value: bool) -> None:
        if not self._loaded:
            return
        self.db.set_setting(key, "1" if value else "0")
        setattr(self, "auto_check" if key == "update_auto" else "prereleases", value)

    # -- fuel grades -------------------------------------------------------

    def edit_fuel(self, fuel_id: int = 0, on_saved=None) -> None:
        """Dialog for a fuel or oil grade; ``on_saved`` receives its id."""
        fuel = self.db.fuel(fuel_id) if fuel_id else None
        color = fuel.color if fuel else NEW_FUEL_COLORS[
            len(self.db.fuels()) % len(NEW_FUEL_COLORS)
        ]

        def accept(values: dict):
            density = parse_float(values["density"])
            if density is None:
                return "Density is not a number"
            shade = values["color"].strip() or color
            try:
                saved = self.db.save_fuel(
                    values["code"], values["name"], density, shade, fuel_id or None,
                    values["product"],
                )
            except StorageError as exc:
                return str(exc)
            self.refresh()
            if on_saved:
                on_saved(saved)
            return None

        def remove() -> None:
            try:
                self.db.delete_fuel(fuel_id)
            except StorageError as exc:
                snack(str(exc))
            self.refresh()

        form(
            "Fuel or oil" if fuel else "New fuel or oil",
            [
                {
                    "key": "product",
                    "label": "Kind",
                    "text": fuel.product if fuel else PRODUCT_FUEL,
                    "options": [(PRODUCT_FUEL, "Fuel"), (PRODUCT_LUBE, "Lube oil")],
                },
                {"key": "code", "label": "Short name, e.g. VLSFO", "text": fuel.code if fuel else ""},
                {"key": "name", "label": "Full name", "text": fuel.name if fuel else ""},
                {
                    "key": "density",
                    "label": "Default density at 15 °C, kg/l",
                    "text": f"{fuel.density:.4f}" if fuel else "",
                    "numeric": True,
                },
                {"key": "color", "label": "Colour (#RRGGBB)", "text": color},
            ],
            accept,
            extra=("Delete", remove) if fuel else None,
        )

    # -- updates -----------------------------------------------------------

    def check_updates_on_start(self) -> None:
        """Quiet check, at most once a day, when the user did not opt out."""
        if self.db.get_setting("update_auto", "1") != "1":
            return
        if self.db.get_setting("update_checked") == date.today().isoformat():
            return
        self.check_updates(silent=True)

    def check_updates(self, silent: bool = False) -> None:
        if self.busy:
            return
        self.busy = True
        if not silent:
            self.update_status = "Checking..."
        prereleases = self.db.get_setting("update_prereleases", "0") == "1"
        version = self.app.version

        def worker() -> None:
            release, error = None, None
            try:
                release = updater.check(version, prereleases)
            except updater.UpdateError as exc:
                error = exc
            Clock.schedule_once(lambda dt: self._checked(release, error, silent))

        threading.Thread(target=worker, daemon=True).start()

    def _checked(
        self, release, error: Optional[updater.UpdateError], silent: bool
    ) -> None:
        self.busy = False
        if error:
            self.update_status = "" if silent else str(error)
            if isinstance(error, updater.RateLimited) and not silent:
                confirm(
                    "Too many checks",
                    f"{error} The page with all versions can be opened at any time.",
                    lambda: webbrowser.open(updater.RELEASES_URL),
                    yes="Open page",
                    no="Close",
                )
            return
        # Remembered only after a successful answer, so a failed request is
        # retried on the next start.
        self.db.set_setting("update_checked", date.today().isoformat())
        if release is None:
            self.update_status = "" if silent else "You have the latest version."
            return
        self.update_status = f"Version {release.version} is available."
        notes = release.notes.strip()
        if len(notes) > 500:
            notes = notes[:500].rstrip() + "..."
        confirm(
            f"Update to {release.version}?",
            notes or "A newer version of BunkerCalc is available.",
            lambda: self.download(release),
            yes="Update",
            no="Later",
        )

    def download(self, release) -> None:
        if not IS_ANDROID:
            webbrowser.open(release.page_url)
            return
        from ...services import android_install

        if not android_install.can_install():
            message(
                "Allow updates",
                "Android asks for a one-time permission to install updates from "
                "BunkerCalc. Allow it on the next screen, come back and tap "
                "Check for updates again.",
                on_close=android_install.open_install_permission_settings,
            )
            return
        if self.app.manager.current != self.name:
            self.app.go(self.name)  # the progress is shown on this screen
        self.busy = True
        self.update_status = "Downloading..."
        target = os.path.join(self.app.cache_dir, updater.UPDATE_FILE)

        def progress(done: int, total: int) -> None:
            if total:
                text = f"Downloading... {done * 100 // total}%"
                Clock.schedule_once(lambda dt: setattr(self, "update_status", text))

        def worker() -> None:
            error = ""
            try:
                updater.download(release, target, progress)
            except updater.UpdateError as exc:
                error = str(exc)
            Clock.schedule_once(lambda dt: self._downloaded(release, target, error))

        threading.Thread(target=worker, daemon=True).start()

    def _downloaded(self, release, path: str, error: str) -> None:
        self.busy = False
        if error:
            self.update_status = error
            return
        self.update_status = "Starting the installer..."
        from ...services import android_install

        try:
            android_install.install_apk(path, self._install_failed)
        except Exception as exc:
            Logger.exception("updater: could not start the installer")
            self._install_failed(f"Could not start the installer: {exc}")
            # Not the file itself: it was just found unfit or not installable.
            webbrowser.open(release.page_url)

    def _install_failed(self, text: str) -> None:
        self.update_status = text
