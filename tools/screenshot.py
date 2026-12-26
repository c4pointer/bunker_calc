"""Render application screens to PNG files without a display.

Usage: SDL_VIDEODRIVER=offscreen python tools/screenshot.py OUT_DIR [light]

The app runs against a throw-away database filled with sample readings, each
screen is opened in turn and saved as OUT_DIR/<screen>.png.

Other phones can be imitated through the environment: SHOT_SIZE=387x835 sets
the screen size in dp, KIVY_METRICS_FONTSCALE=1.3 the system font size.
For sharper pictures double both SHOT_SIZE and KIVY_METRICS_DENSITY. The sample
report is saved as OUT_DIR/report.pdf.
"""

import json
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
from bunkercalc.core.report_table import ReportDetails  # noqa: E402
from bunkercalc.services import updater  # noqa: E402
from bunkercalc.ui.app import BunkerCalcApp  # noqa: E402

# Every start checks for updates, and GitHub allows only 60 checks an hour.
updater.check = lambda *_args, **_kwargs: None

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
THEME = "Light" if len(sys.argv) > 2 and sys.argv[2] == "light" else "Dark"
VESSELS = ("Ocean Star", "Northern Light")  # made-up names
SAMPLE = {  # tank: (level in cm or volume in m3, temperature)
    "1P": (88, 45), "2P": (120, 48), "2S": (104, 47), "3P": (72, 44),
    "3S": (60, 42), "4P": (300, 50), "4S": (285, 50), "1S": (95, 22),
    "SettlPort": (28.4, 72), "ServPort": (31.5, 85), "SettlStbd": (24.1, 70),
    "ServStbd": (30.2, 86), "SettlLS": (19.8, 68), "ServLS": (22.6, 84),
    "SettlDO": (16.5, 31), "ServDO": (18, 30), "LO Storage": (21.3, 34),
    "LO Sump": (12.8, 52),
}


def fill(app) -> None:
    db = app.db
    shown_first = sorted(db.vessels(), key=lambda vessel: vessel.id != app.vessel_id)
    for vessel, name in zip(shown_first, VESSELS):
        db.rename_vessel(vessel.id, name)
    app.vessel_name = VESSELS[0]
    lube = db.save_fuel("LO", "Lubricating oil", 0.895, "#7BC67E", product="lube")
    for name, capacity in (("LO Storage", 30), ("LO Sump", 18)):
        db.add_tank(app.vessel_id, name, lube, "direct", capacity=capacity)
    for tank in db.tanks(app.vessel_id):
        if tank.name not in SAMPLE:
            continue
        reading, temp = SAMPLE[tank.name]
        product = db.fuel(tank.fuel_id).product
        got = measure(tank.mode, db.table(tank.id), reading, temp, tank.density,
                      product=product)
        db.add_reading(tank.id, got.level, 0, temp, tank.density, got.volume,
                       got.result.vcf, got.mass)
    db.set_setting(f"report_details:{app.vessel_id}", json.dumps({
        "port": "Rotterdam", "voyage": "124-W", "officer": "J. Smith",
        "position": "Chief Engineer"}))


def save_report(app) -> None:
    details = ReportDetails("Rotterdam", "124-W", "J. Smith", "Chief Engineer")
    _, content = app.manager.get_screen("report").render("pdf", details)
    (OUT / "report.pdf").write_bytes(content)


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

    def home():
        return app.manager.get_screen("home")

    def close_dialogs():
        for child in list(Window.children):
            if hasattr(child, "dismiss"):
                child.dismiss()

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
            ("home_filter", lambda: home().toggle_filter(app.db.fuel_by_code("MDO").id)),
            ("new_fuel", lambda: (home().toggle_filter(0), home().add_fuel())),
            ("tank", lambda: (close_dialogs(), app.open_tank(tank_id("1P")), typed("92.5"),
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
            ("report_details", lambda: (save_report(app),
                                        app.go("report_details", kind="pdf"))),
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
