"""Render application screens to PNG files without a display.

Usage: SDL_VIDEODRIVER=offscreen python tools/screenshot.py OUT_DIR [light]

The app runs against a throw-away database filled with sample readings, each
screen is opened in turn and saved as OUT_DIR/<screen>.png.

Other phones can be imitated through the environment: SHOT_SIZE=387x835 sets
the screen size in dp, KIVY_METRICS_FONTSCALE=1.3 the system font size.
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("KIVY_NO_ARGS", "1")
os.environ.setdefault("KIVY_NO_FILELOG", "1")

from kivy.config import Config  # noqa: E402

WIDTH, HEIGHT = os.environ.get("SHOT_SIZE", "412x892").split("x")
Config.set("graphics", "width", WIDTH)
Config.set("graphics", "height", HEIGHT)
Config.set("kivy", "log_level", "warning")

from kivy.clock import Clock  # noqa: E402
from kivy.core.window import Window  # noqa: E402

from bunkercalc.core.calc import measure  # noqa: E402
from bunkercalc.ui.app import BunkerCalcApp  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
THEME = "Light" if len(sys.argv) > 2 and sys.argv[2] == "light" else "Dark"
SAMPLE = {"1P": (88, 45), "2P": (120, 48), "3S": (60, 42), "4P": (300, 50),
          "1S": (95, 22), "ServPort": (31.5, 85), "ServDO": (18, 30)}


def fill(app) -> None:
    db = app.db
    for tank in db.tanks(app.vessel_id):
        if tank.name not in SAMPLE:
            continue
        reading, temp = SAMPLE[tank.name]
        got = measure(tank.mode, db.table(tank.id), reading, temp, tank.density)
        db.add_reading(tank.id, got.level, 0, temp, tank.density, got.volume,
                       got.result.vcf, got.mass)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    workdir = tempfile.mkdtemp(prefix="bunkercalc-shots-")
    app = BunkerCalcApp(db_path=os.path.join(workdir, "shots.db"))
    steps = []

    def shot(name):
        def run(_dt):
            Window.screenshot(name=str(OUT / f"{name}.png"))
        return run

    def tank_id(name):
        return next(t.id for t in app.db.tanks(app.vessel_id) if t.name == name)

    def typed(keys):
        screen = app.manager.get_screen("tank")
        for key in keys:
            screen.press(key)

    def plan(_dt):
        app.set_theme(THEME)
        fill(app)
        app.manager.transition.duration = 0
        sample_csv = (
            "Sounding (mm);Trim -1.0 m;Trim 0.0 m;Trim 1.0 m\n"
            + "".join(f"{i * 100};{i * 4.1:.2f};{i * 4.6:.2f};{i * 5.05:.2f}\n"
                      for i in range(40))
        ).encode()
        actions = [
            ("home", lambda: app.home()),
            ("tank", lambda: (app.open_tank(tank_id("1P")), typed("92.5"),
                              typed(["next"]), typed("46"))),
            ("tank_saved", lambda: (app.back(), app.open_tank(tank_id("2P")))),
            ("tank_ullage", lambda: (app.back(), app.open_tank(tank_id("1P")), typed("114"),
                                     app.manager.get_screen("tank").field_tapped("level"))),
            ("tank_error", lambda: typed(["next", "next", "9", "9", "9"])),
            ("tank_direct", lambda: (app.back(), app.open_tank(tank_id("ServPort")),
                                     typed("42.3"))),
            ("history", lambda: app.go("history", tank_id=tank_id("1P"))),
            ("tank_edit", lambda: (app.home(), app.go("tank_edit", tank_id=tank_id("1P")))),
            ("import", lambda: app.go("import", tank_id=tank_id("1P"), data=sample_csv,
                                      filename="No1_HFO_P.csv")),
            ("table", lambda: (app.home(), app.go("table", tank_id=tank_id("2P")))),
            ("vessels", lambda: (app.home(), app.go("vessels"))),
            ("settings", lambda: (app.home(), app.go("settings"))),
            ("report", lambda: (app.home(), app.go("report"))),
            ("report_details", lambda: app.go("report_details", kind="pdf")),
        ]
        delay = 0.6
        for name, action in actions:
            Clock.schedule_once(lambda _dt, action=action: action(), delay)
            Clock.schedule_once(shot(name), delay + 0.9)
            delay += 1.3
        Clock.schedule_once(lambda _dt: app.stop(), delay + 0.3)

    Clock.schedule_once(plan, 0.8)
    app.run()
    # Kivy appends a counter to screenshot names: home0001.png -> home.png
    for path in OUT.glob("*0001.png"):
        path.replace(path.with_name(path.name.replace("0001", "")))


if __name__ == "__main__":
    main()
