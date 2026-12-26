"""Application object: storage, theme and navigation between screens."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from kivy.animation import Animation
from kivy.base import EventLoop
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
from kivy.lang import Builder
from kivy.logger import Logger
from kivy.metrics import dp
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.screenmanager import SlideTransition
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex, platform
from kivymd.app import MDApp
from kivymd.uix.screenmanager import MDScreenManager

from .. import __version__
from ..data import vessel_io
from ..data.db import Database
from ..services import crashlog, desktop, splash
from ..services.updater import UPDATE_FILE
from .compat import patch_kivymd_ripple

patch_kivymd_ripple()  # must run before any KivyMD card is created

from . import widgets  # noqa: E402,F401  (registers widget classes for kv)
from .dialogs import message, snack, top_dialog  # noqa: E402
from .screens.history import HistoryScreen  # noqa: E402
from .screens.home import HomeScreen  # noqa: E402
from .screens.import_preview import ImportScreen  # noqa: E402
from .screens.report import ReportScreen  # noqa: E402
from .screens.report_details import ReportDetailsScreen  # noqa: E402
from .screens.settings import SettingsScreen  # noqa: E402
from .screens.table import TableScreen  # noqa: E402
from .screens.tank import TankScreen  # noqa: E402
from .screens.tank_edit import TankEditScreen  # noqa: E402
from .screens.trends import TrendsScreen  # noqa: E402
from .screens.vessels import VesselsScreen  # noqa: E402

UI_DIR = Path(__file__).resolve().parent
ASSETS_DIR = UI_DIR.parent / "assets"
KV_FILES = (
    "widgets", "home", "tank", "tank_edit", "import_preview", "table", "history",
    "vessels", "settings", "report", "report_details", "trends",
)
SCREENS = (
    HomeScreen, TankScreen, TankEditScreen, ImportScreen, TableScreen,
    HistoryScreen, VesselsScreen, SettingsScreen, ReportScreen,
    ReportDetailsScreen, TrendsScreen,
)
SPLASH_COLOR = "#0E1B2A"  # android.presplash_color in buildozer.spec
FRAMES_UNDER_SPLASH = 2
STARTS_SETTING = "unfinished_starts"
MAX_FAILED_STARTS = 2
WIDE = 900  # dp, from this width on the desktop layout is used
PAGE = 720  # dp, forms and lists do not get wider
BACK_KEYS = (27, 1001)  # Escape on desktop, Back on Android


class Curtain(Widget):
    """Plain cover in the colour of the loading screen.

    It hides the half-drawn first frame and then fades, so the loading screen
    melts into the app. Touches pass through it.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas:
            Color(*get_color_from_hex(SPLASH_COLOR))
            self._cover = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update, size=self._update)

    def _update(self, *_args) -> None:
        self._cover.pos, self._cover.size = self.pos, self.size


class BunkerCalcApp(MDApp):
    title = "BunkerCalc"
    version = StringProperty(__version__)
    vessel_id = NumericProperty(0)
    vessel_name = StringProperty("")
    wide = BooleanProperty(False)

    def __init__(self, db_path: Optional[str] = None, **kwargs):
        super().__init__(**kwargs)
        self._db_path = db_path
        self._history: list[str] = []
        self.updated = False
        self.safe_start = False
        self.db: Database = None  # type: ignore[assignment]
        self.manager: MDScreenManager = None  # type: ignore[assignment]

    # -- start-up ----------------------------------------------------------

    def build(self):
        # See _open_curtain(): the app removes the loading screen itself.
        EventLoop.remove_android_splash = lambda *_args: None
        self.icon = str(ASSETS_DIR / "icon.png")
        path = self._db_path or os.path.join(self.user_data_dir, "bunkercalc.db")
        self.db = Database(path)
        first_start = vessel_io.seed_defaults(self.db) > 0
        self.updated = self._finish_update(first_start)

        Window.bind(width=self._note_width)
        self._note_width()
        self.theme_cls.theme_style = self.db.get_setting("theme", "Dark")
        self.theme_cls.primary_palette = "Steelblue"
        Window.softinput_mode = "below_target"

        for name in KV_FILES:
            Builder.load_file(str(UI_DIR / "kv" / f"{name}.kv"))
        self.manager = MDScreenManager(transition=SlideTransition(duration=0.16))
        for screen in SCREENS:
            self.manager.add_widget(screen())

        stored = int(self.db.get_setting("vessel_id", "0") or 0)
        vessels = self.db.vessels()
        if self.db.vessel(stored) is None:
            stored = vessels[0].id if vessels else 0
        # Counted up here and cleared once the app is on the screen. A vessel
        # that keeps the app from starting must not lock the user out.
        failed = int(self.db.get_setting(STARTS_SETTING, "0") or 0)
        self.db.set_setting(STARTS_SETTING, str(failed + 1))
        self.safe_start = failed >= MAX_FAILED_STARTS
        if self.safe_start:
            stored = 0
        self.select_vessel(stored, navigate=False)
        return self.manager

    def on_start(self) -> None:
        Window.bind(on_keyboard=self._on_keyboard)
        self.manager.current_screen.refresh()
        self._note_device()
        if self.safe_start:
            self.go("vessels")
            message(
                "Choose a vessel",
                "BunkerCalc could not start properly the last times, so no vessel "
                "is opened. If it happens with one vessel only, delete that one.",
            )
        report = crashlog.previous_report()
        if report:
            # Shown without any tap: taps may be what crashes the app.
            self.go("report", crash=report)
        self.manager.get_screen("settings").check_updates_on_start()
        # Takes a noticeable time on a phone, so it is done while the loading
        # screen is still playing.
        self.manager.get_screen("tank").build_keypad()
        self._open_curtain()

    def _open_curtain(self) -> None:
        """Melt the loading screen into the app once the app is really drawn.

        Kivy removes the loading screen before its first frame is on the
        display, and that frame is slow: a black screen would flash by.
        """
        curtain = Curtain()
        Window.add_widget(curtain)
        fade = Animation(opacity=0, duration=0.35, t="out_quad")
        fade.bind(on_complete=lambda *_args: self._started(curtain))
        flips = []

        def count(*_args) -> None:
            flips.append(1)  # called just before a frame goes to the display
            if len(flips) <= FRAMES_UNDER_SPLASH:
                return
            Window.unbind(on_flip=count)
            if platform == "android":
                splash.release()
            Clock.schedule_once(lambda _dt: fade.start(curtain), 0)

        Window.bind(on_flip=count)

    def _finish_update(self, first_start: bool) -> bool:
        """Clean up after an update; returns whether this start follows one."""
        known = self.db.get_setting("version")
        self.db.set_setting("version", self.version)
        if first_start or known == self.version:
            return False
        try:  # the downloaded package is of no use any more
            os.remove(os.path.join(self.cache_dir, UPDATE_FILE))
        except OSError:
            pass
        return True

    def _started(self, curtain) -> None:
        Window.remove_widget(curtain)
        self.db.set_setting(STARTS_SETTING, "0")
        if self.updated:
            snack(f"Updated to {self.version}")

    def _note_device(self) -> None:
        crashlog.note(f"BunkerCalc {self.version}")
        try:
            from kivy.graphics import opengl

            for name in ("GL_VENDOR", "GL_RENDERER", "GL_VERSION"):
                value = opengl.glGetString(getattr(opengl, name))
                crashlog.note(f"{name} {value.decode(errors='replace')}")
            if platform == "android":
                from jnius import autoclass

                build = autoclass("android.os.Build")
                release = autoclass("android.os.Build$VERSION").RELEASE
                crashlog.note(f"{build.MANUFACTURER} {build.MODEL}, Android {release}")
        except Exception as exc:  # must never stop the app from starting
            crashlog.note(f"device details are not available: {exc!r}")

    def on_pause(self) -> bool:
        # Android may end a paused app without any further notice.
        self.manager.current_screen.commit()
        return True

    def on_stop(self) -> None:
        if platform != "android" and self._db_path is None:
            desktop.save_window_size(*Window.size)
        if self.db is not None:
            self.db.close()

    # -- layout ------------------------------------------------------------

    def _note_width(self, *_args) -> None:
        self.wide = Window.width >= dp(WIDE)

    def gutter(self, width: float, least: float) -> float:
        """Side padding that keeps a page readable in a wide window."""
        return max(least, (width - dp(PAGE)) / 2 + least)

    # -- navigation --------------------------------------------------------

    def go(self, name: str, **params) -> None:
        """Open a screen, remembering the current one for ``back()``."""
        crashlog.note(f"go {name}")
        self.manager.current_screen.commit()
        screen = self.manager.get_screen(name)
        screen.setup(**params)
        if self.manager.current != name:
            self._history.append(self.manager.current)
            self.manager.transition.direction = "left"
            self.manager.current = name
        else:
            screen.refresh()

    def back(self) -> bool:
        """Return to the previous screen; ``False`` when already at home."""
        if not self._history:
            return False
        crashlog.note(f"back to {self._history[-1]}")
        self.manager.current_screen.commit()
        self.manager.transition.direction = "right"
        self.manager.current = self._history.pop()
        return True

    def home(self) -> None:
        self.manager.current_screen.commit()
        self._history.clear()
        if self.manager.current != "home":
            self.manager.transition.direction = "right"
            self.manager.current = "home"
        else:
            self.manager.current_screen.refresh()

    def _on_keyboard(self, _window, key, _scancode=None, codepoint=None,
                     modifiers=(), *_args) -> bool:
        dialog = top_dialog()
        if dialog is not None:
            if key in BACK_KEYS:
                dialog.dismiss()
                return True
            return False
        if key not in BACK_KEYS:
            return self.manager.current_screen.key_pressed(key, codepoint, modifiers)
        # Returning False at the home screen lets Android close the app.
        return self.back()

    # -- shared actions ----------------------------------------------------

    def select_vessel(self, vessel_id: int, navigate: bool = True) -> None:
        vessel = self.db.vessel(vessel_id) if vessel_id else None
        self.vessel_id = vessel.id if vessel else 0
        self.vessel_name = vessel.name if vessel else ""
        self.db.set_setting("vessel_id", str(self.vessel_id))
        if navigate:
            self.home()

    def open_tank(self, tank_id: int) -> None:
        self.go("tank", tank_id=tank_id)

    def set_theme(self, style: str) -> None:
        self.theme_cls.theme_style = style
        self.db.set_setting("theme", style)

    @property
    def export_dir(self) -> str:
        return os.path.join(self.user_data_dir, "export")

    @property
    def cache_dir(self) -> str:
        path = os.path.join(self.user_data_dir, "cache")
        os.makedirs(path, exist_ok=True)
        return path


def run(db_path: Optional[str] = None) -> None:
    try:
        BunkerCalcApp(db_path=db_path).run()
    except Exception:
        Logger.exception("BunkerCalc: fatal error")
        raise
