"""Drive the real application through its main flows.

The test needs an OpenGL window, so it only runs when BUNKERCALC_UI_TESTS=1.
Without a display use the SDL offscreen driver or xvfb::

    BUNKERCALC_UI_TESTS=1 SDL_VIDEODRIVER=offscreen pytest tests/test_ui_smoke.py
"""

import os
import time

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("BUNKERCALC_UI_TESTS") != "1",
    reason="set BUNKERCALC_UI_TESTS=1 to run the UI smoke test",
)

CSV = (
    "Ullage (mm);Trim -1.0 m;Trim 0.0 m;Trim 1.0 m\n"
    "0;90;100;110\n"
    "500;45;50;55\n"
    "1000;0;0;0\n"
).encode()


def test_main_flows(tmp_path, monkeypatch):
    from bunkercalc.services import desktop, updater

    # No dialogs on the screen of whoever runs the tests, no files at home.
    monkeypatch.setattr(desktop, "dialog_tool", lambda: None)
    # Every start checks for updates, and GitHub allows only 60 checks an hour.
    monkeypatch.setattr(updater, "check", lambda *_args: None)
    monkeypatch.setattr(desktop, "documents_dir", lambda: tmp_path / "Documents")
    os.environ.setdefault("KIVY_NO_ARGS", "1")
    os.environ.setdefault("KIVY_NO_FILELOG", "1")
    from kivy.base import EventLoop
    from kivy.clock import Clock
    from kivy.core.window import Window
    from kivy.input.motionevent import MotionEvent

    from bunkercalc.core.models import LEVEL_ULLAGE, MODE_DIRECT
    from bunkercalc.ui.app import BunkerCalcApp

    app = BunkerCalcApp(db_path=str(tmp_path / "ui.db"))
    done = []
    RETRY = object()  # returned by a step whose precondition is not met yet
    deadline = [0.0]
    pressed = []
    tapped = []
    exported = []

    def screen(name):
        return app.manager.get_screen(name)

    def keys(sequence):
        for key in sequence:
            screen("tank").press(key)

    class Touch(MotionEvent):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, is_touch=True, type_id="touch", **kwargs)
            self.profile = ["pos"]

        def depack(self, args):
            self.sx, self.sy = args
            super().depack(args)

    def touch_opens_a_tank():
        """A finger tap, unlike the direct calls below, goes through layout."""
        card = screen("home").ids.tank_list.children[-1]
        if card.width <= 300:
            return RETRY  # the first layout pass is not done yet
        assert card.tank_name == "1P"
        x, y = card.to_window(*card.center)
        touch = Touch("test", 1, (x / Window.width, y / Window.height))
        EventLoop.post_dispatch_input("begin", touch)
        EventLoop.post_dispatch_input("end", touch)

    def press_is_drawn_without_a_framebuffer():
        """The shader ripple of KivyMD crashes the driver of Adreno GPUs."""
        from kivy.graphics import Fbo

        key = screen("tank").ids.keypad.children[-1]
        if app.manager.current != "tank" or key.width <= 50:
            return RETRY
        if screen("tank").x != 0 or app.manager.transition.is_active:
            return RETRY  # the screen is still sliding in
        if not pressed:
            pressed.append(key.collide_point(*key.center))
            x, y = key.to_window(*key.center)
            touch = Touch("test", 2, (x / Window.width, y / Window.height))
            EventLoop.post_dispatch_input("begin", touch)
            pressed.append(touch)
            return RETRY
        shapes = key.active_canvas.get_group("m3_ripple_behavior")
        if len(pressed) == 2:
            if not any(getattr(shape, "a", 0) > 0.1 for shape in shapes):
                return RETRY  # still fading in
            assert not any(isinstance(shape, Fbo) for shape in shapes)
            EventLoop.post_dispatch_input("end", pressed[1])
            pressed.append("released")
        if key.active_canvas.get_group("m3_ripple_behavior"):
            return RETRY  # still fading out
        assert screen("tank").fields["level"].text == "7"

    def touched_tank_is_open():
        if app.manager.current != "tank":
            return RETRY
        assert screen("tank").title == "1P"
        app.home()

    def loading_cover_is_gone():
        from bunkercalc.ui.app import Curtain

        if any(isinstance(child, Curtain) for child in Window.children):
            return RETRY

    def home_cards_follow_the_vessel():
        """Cards are reused, so nothing of the previous vessel may remain."""
        box = screen("home").ids.tank_list
        ocean = app.vessel_id
        before = list(box.children)
        first = app.db.tanks(ocean)[0]
        reading = app.db.add_reading(first.id, 50, 0, 15, 0.95, 42.0, 1.0, 40.0)
        app.home()
        assert list(box.children) == before  # updated in place
        assert box.children[-1].mass_text == "40.00 MT"
        small = app.db.add_vessel("Two Tanks")
        fuel = app.db.fuel_by_code("MDO").id
        ids = [app.db.add_tank(small, name, fuel) for name in ("A", "B")]
        app.select_vessel(small)
        cards = list(reversed(box.children))
        assert [(c.tank_id, c.tank_name) for c in cards] == list(zip(ids, "AB"))
        assert [(c.fuel_code, c.mass_text, c.fill_ratio) for c in cards] == [
            ("MDO", "-", -1)
        ] * 2
        app.db.delete_reading(reading)
        app.select_vessel(ocean)
        names = [c.tank_name for c in reversed(box.children)]
        assert names == [tank.name for tank in app.db.tanks(ocean)]
        app.db.delete_vessel(small)

    def bundled_vessel():
        assert app.vessel_name == "Viking Ocean"
        assert len(screen("home").ids.tank_list.children) == 17
        tank = next(t for t in app.db.tanks(app.vessel_id) if t.name == "1P")
        app.open_tank(tank.id)
        keys("50")
        keys(["next"])
        keys("40")
        calc = screen("tank")
        assert calc.measurement.volume == pytest.approx(42.69)
        assert calc.mass_text.endswith("MT")
        calc.save()
        reading = app.db.last_reading(tank.id)
        assert (reading.level, reading.temperature) == (50.0, 40.0)
        assert app.manager.current == "home"

    def update_is_noticed_once():
        package = os.path.join(app.cache_dir, "update.apk")
        kept = open(package, "rb").read() if os.path.exists(package) else None
        assert app.updated is False  # a fresh install is not an update
        for known, updated in ((app.version, False), ("2.0.0-beta.1", True)):
            app.db.set_setting("version", known)
            open(package, "wb").close()
            assert app._finish_update(first_start=False) is updated
            assert os.path.exists(package) is not updated
        assert app._finish_update(first_start=False) is False  # said only once
        if kept is not None:
            open(package, "wb").write(kept)

    def fuels_filter_the_tanks():
        home = screen("home")
        rows = {row.fuel_code: row for row in home.ids.totals.children}
        shown = lambda: {card.fuel_code for card in home.ids.tank_list.children}
        rows["MDO"].dispatch("on_release")
        assert shown() == {"MDO"} and len(home.ids.tank_list.children) == 3
        assert rows["MDO"].selected and rows["HFO"].dimmed
        assert home.list_title == "Tanks: MDO only"
        app.open_tank(home.ids.tank_list.children[0].tank_id)
        app.back()
        assert shown() == {"MDO"}  # still filtered when coming back
        home.add_tank()
        assert screen("tank_edit").fuel_text.startswith("MDO")
        app.back()
        rows["HFO"].dispatch("on_release")
        assert shown() == {"HFO"} and len(home.ids.tank_list.children) == 14
        rows["HFO"].dispatch("on_release")  # the same again: all tanks
        assert len(home.ids.tank_list.children) == 17 and home.list_title == "Tanks"

    def lube_oil_is_calculated_as_oil():
        home, calc = screen("home"), screen("tank")
        home.open_add_menu(home)
        home._menu.dismiss()
        home.add_fuel()  # the dialog with the kind of product opens
        oil = app.db.save_fuel("LO", "Lube oil", 0.9, "#BA68C8", product="lube")
        tank = app.db.add_tank(app.vessel_id, "LO day", oil, mode=MODE_DIRECT)
        app.home()
        assert "LO" in {row.fuel_code for row in home.ids.totals.children}
        app.open_tank(tank)
        keys("10")
        calc.activate("temp")
        keys("60")
        assert "VCF 0.9683" in calc.note_text  # Table 54D, not 54B
        app.home()
        app.db.delete_tank(tank)
        app.db.delete_fuel(oil)
        home.refresh()

    def text_in_dialogs_is_never_markup():
        from bunkercalc.ui import dialogs

        bad = "[font=nofont]x[/font]"
        dialogs.snack(bad)
        dialogs.confirm(bad, bad, lambda: None).dismiss()
        dialogs.message(bad, bad).dismiss()
        dialogs.form(bad, [], lambda values: None, text=bad).dismiss()

    def same_reading_is_not_saved_by_accident():
        calc = screen("tank")
        tank = next(t for t in app.db.tanks(app.vessel_id) if t.name == "4S")
        app.open_tank(tank.id)
        keys("100")
        calc.save()
        app.open_tank(tank.id)
        calc.save()  # asks first
        assert len(app.db.readings(tank.id)) == 1 and app.manager.current == "tank"
        calc._store_reading()
        assert len(app.db.readings(tank.id)) == 2
        for reading in app.db.readings(tank.id):
            app.db.delete_reading(reading.id)
        app.home()

    def density_belongs_to_the_tank():
        """It can be set without a level, and no reading is made of it."""
        tanks = {t.name: t for t in app.db.tanks(app.vessel_id)}
        one, two = tanks["2P"], tanks["2S"]
        calc = screen("tank")
        density = lambda tank: app.db.tank(tank.id).density

        app.open_tank(one.id)
        calc.activate("density")
        keys("0.9321")
        assert density(one) == one.density  # still typing
        app.back()
        assert density(one) == 0.9321
        assert density(two) == two.density  # the neighbour keeps its fuel
        assert app.db.last_reading(one.id) is None
        card = next(c for c in screen("home").ids.tank_list.children
                    if c.tank_id == one.id)
        assert "0.9321" in card.detail_text

        app.open_tank(one.id)
        assert calc.fields["density"].text == "0.9321"
        calc.activate("density")
        keys("0.94")
        calc.activate("temp")  # moving to another field is enough
        assert density(one) == 0.94
        calc.activate("density")
        keys("951")  # kg/m3 is understood too
        calc.save()
        assert density(one) == 0.951 and app.manager.current == "tank"
        calc.activate("temp")
        calc.activate("density")
        keys(["back", "back"])  # corrects digit by digit
        assert calc.fields["density"].text == "9"
        keys(["clear"])
        keys("5")
        assert calc.has_error and calc.fields["density"].invalid
        app.go("tank_edit", tank_id=one.id)
        assert density(one) == 0.951  # nonsense is not stored
        assert screen("tank_edit").ids.density.text == "0.9510"
        app.back()
        calc.activate("density")
        keys("0.96")
        assert app.on_pause() and density(one) == 0.96  # app put to background
        app.home()

    def level_field_swaps_to_ullage():
        tank = next(t for t in app.db.tanks(app.vessel_id) if t.name == "1P")
        app.open_tank(tank.id)  # its table ends at 154 cm
        calc = screen("tank")
        field = calc.fields["level"]
        keys("114")
        volume = calc.measurement.volume
        field.dispatch("on_release")
        assert (field.label, field.text) == ("Ullage", "40")
        assert calc.measurement.volume == volume  # same fuel level
        assert "154 - 40 = sounding 114 cm" in calc.note_text
        keys("54")  # replaces the converted number
        assert field.text == "54"
        assert calc.measurement.level == 100
        assert calc.measurement.volume == pytest.approx(95.64)
        keys(["clear"])
        keys("200")
        assert calc.measurement is None and "exceeds the height" in calc.note_text
        keys(["clear"])
        keys("54")
        calc.fields["temp"].dispatch("on_release")
        field.dispatch("on_release")  # only selects the field again
        assert field.label == "Ullage"
        calc.save()
        reading = app.db.last_reading(tank.id)
        assert (reading.level, reading.measured) == (100, 54)

        # The choice is remembered; a taller tank moves the sounding.
        tank = app.db.tank(tank.id)
        app.db.update_tank(tank.id, tank.name, tank.fuel_id, tank.mode,
                           tank.density, tank.level_kind, height=160)
        app.open_tank(tank.id)
        assert calc.fields["level"].label == "Ullage"
        keys("60")
        assert calc.measurement.level == 100
        app.go("tank_edit", tank_id=tank.id)
        assert screen("tank_edit").ids.height.text == "160"
        screen("tank_edit").ids.height.text = ""
        screen("tank_edit").save()
        assert app.db.tank(tank.id).height is None
        assert calc.fields["level"].label == "Ullage"
        calc.swap_level_kind()
        app.home()

    def saved_reading_is_shown_again():
        tanks = {t.name: t for t in app.db.tanks(app.vessel_id)}
        calc = screen("tank")

        def reopen(tank):
            app.home()
            app.open_tank(tank.id)

        tank = tanks["3P"]
        app.open_tank(tank.id)
        assert calc.fields["level"].text == "" and calc.measurement is None
        keys("87.5")
        calc.activate("temp")
        keys("45")
        mass, volume = calc.mass_text, calc.volume_text
        calc.save()
        app.open_tank(tank.id)
        assert calc.fields["level"].text == "87.5"
        assert (calc.mass_text, calc.volume_text) == (mass, volume)
        assert "Last saved: 87.5 cm" in calc.previous_text

        # Looking is not saving, and a new number replaces the old one.
        reopen(tank)
        assert len(app.db.readings(tank.id)) == 1
        keys("60")
        assert calc.fields["level"].text == "60"
        reopen(tank)
        assert calc.fields["level"].text == "87.5"

        # Another density gives another mass at once; Save keeps it.
        calc.activate("density")
        keys("0.9")
        assert calc.mass_text != mass
        calc.save()
        assert app.db.last_reading(tank.id).density == 0.9
        assert app.db.last_reading(tank.id).level == 87.5

        # Entered as ullage, shown as ullage.
        app.open_tank(tank.id)
        calc.swap_level_kind()
        keys("40.5")
        calc.save()
        app.open_tank(tank.id)
        assert calc.fields["level"].label == "Ullage"
        assert calc.fields["level"].text == "40.5"
        assert calc.measurement is not None
        calc.swap_level_kind()

        # A table that no longer covers the level leaves the field empty.
        rows = app.db.table(tank.id).rows()
        app.db.set_table(tank.id, [(0, 0, 0.0), (0, 10, 5.0)])
        reopen(tank)
        assert calc.fields["level"].text == "" and not calc.has_error
        app.db.set_table(tank.id, rows)

        direct = tanks["ServPort"]
        reopen(direct)
        keys("31.5")
        calc.save()
        app.open_tank(direct.id)
        assert calc.fields["level"].text == "31.5" and calc.measurement.volume == 31.5
        app.home()

    def bad_input_is_reported():
        tank = next(t for t in app.db.tanks(app.vessel_id) if t.name == "1P")
        app.open_tank(tank.id)
        calc = screen("tank")
        keys("999")
        assert calc.measurement is None and calc.has_error
        assert "outside the table" in calc.note_text
        before = len(app.db.readings(tank.id))
        calc.save()  # must refuse
        assert len(app.db.readings(tank.id)) == before
        assert app.manager.current == "tank"
        app.home()

    def new_vessel_and_tank():
        vessel_id = app.db.add_vessel("Smoke Test")
        app.select_vessel(vessel_id)
        assert screen("home").has_tanks is False
        app.go("tank_edit", tank_id=0)
        edit = screen("tank_edit")
        edit.ids.name.text = "Cargo 1"
        edit.ids.density.text = "0,9321"  # decimal comma is accepted
        assert edit._store()
        tank = app.db.tanks(vessel_id)[0]
        assert (tank.name, tank.density) == ("Cargo 1", 0.9321)

        app.go("import", tank_id=tank.id, data=CSV, filename="cargo1.csv")
        preview = screen("import")
        assert preview.valid and preview.ids.unit.value == "mm"
        assert preview.ids.kind.value == LEVEL_ULLAGE
        preview.save()
        table = app.db.table(tank.id)
        assert table.trims == (-1.0, 0.0, 1.0)
        assert table.max_level == 100.0  # 1000 mm
        assert app.db.tank(tank.id).level_kind == LEVEL_ULLAGE

        app.go("table", tank_id=tank.id)
        editor = screen("table")
        assert len(editor.ids.rows.data) == 3
        assert editor._apply(25.0, {"v0": "70", "v1": "75", "v2": "80"}) is None
        assert editor._apply(30.0, {"v0": "", "v1": "", "v2": ""}) == "Enter a volume"
        assert app.db.table(tank.id).lookup(25, 0).volume == 75.0

        app.home()
        app.open_tank(tank.id)
        calc = screen("tank")
        assert list(calc.fields) == ["level", "temp", "density", "trim"]
        keys("50")
        keys(["next", "next", "next"])
        keys("0.5")
        assert calc.measurement.volume == pytest.approx(52.5)
        calc.save()
        assert app.db.vessel(vessel_id).trim == 0.5

    def direct_tank_and_other_screens():
        fuel = app.db.fuel_by_code("MDO")
        tank_id = app.db.add_tank(app.vessel_id, "Service", fuel.id, mode=MODE_DIRECT)
        app.home()
        app.open_tank(tank_id)
        keys("12.5")
        calc = screen("tank")
        assert calc.measurement.volume == 12.5
        calc.save()

        app.go("history", tank_id=tank_id)
        assert len(screen("history").ids.rows.children) == 1
        app.home()
        app.go("report", crash="KeyError: 'boom'")
        assert screen("report").title == "Crash report"
        assert "KeyError: 'boom'" in screen("report").text
        app.home()
        app.go("report")
        assert screen("report").title == "Bunker report"
        assert "Service" in screen("report").text
        assert "MDO:" in screen("report").text
        for kind, magic in (("pdf", b"%PDF"), ("xlsx", b"PK"), ("csv", b"\xef\xbb\xbf")):
            name, content = screen("report").render(kind)
            assert name.endswith("." + kind) and content.startswith(magic)
        screen("report").export("pdf")
        ask = screen("report_details")
        assert app.manager.current == "report_details" and ask.kind_name == "PDF"
        assert ask.ids.port.text == "" and ask.ids.date.text
        ask.ids.port.text, ask.ids.date.text = "  Odesa ", "nonsense"
        ask.create()
        assert ask.error and not ask.busy  # nothing is made with a wrong date
        ask.ids.date.text = "31.12.2026"
        ask.create()
        assert ask.busy and not ask.error
        app.back()
        screen("report").export("csv")
        assert ask.ids.port.text == "Odesa"  # offered again for this vessel
        app.back()
        app.home()
        # An opted-out update check must stay off when the screen loads.
        app.db.set_setting("update_auto", "0")
        app.go("settings")
        assert screen("settings").auto_check is False
        assert app.db.get_setting("update_auto") == "0"
        screen("settings").set_flag("update_prereleases", True)
        assert app.db.get_setting("update_prereleases") == "1"
        assert len(screen("settings").ids.fuels.children) == 2
        app.set_theme("Light")
        app.set_theme("Dark")
        # Dialogs must open with every button and field in place.
        screen("settings").edit_fuel(fuel.id)
        screen("settings").edit_fuel(0)
        from bunkercalc.ui import dialogs

        dialogs.confirm("Delete?", "Really?", lambda: None).dismiss()
        dialogs.message("Note", "Text").dismiss()
        app.home()
        app.go("vessels")
        assert len(screen("vessels").ids.rows.children) == 3
        app.home()
        totals = {total.fuel.code: total for total in app.db.totals(app.vessel_id)}
        assert totals["MDO"].volume == 12.5
        assert len(screen("home").ids.totals.children) == 2

    def trends_follow_the_readings():
        from datetime import datetime, timedelta

        trends = screen("trends")
        ship = app.db.add_vessel("Trends")
        app.select_vessel(ship)
        app.go("trends")
        assert "No readings yet" in trends.empty_text and not trends.has_points
        app.home()

        fuel = app.db.fuel_by_code("HFO").id
        one, two = (app.db.add_tank(ship, name, fuel, mode=MODE_DIRECT) for name in "AB")

        def sound(days_ago, *masses):
            when = datetime.now() - timedelta(days=days_ago)
            for tank, mass in zip((one, two), masses):
                app.db.add_reading(tank, None, 0, 15, 0.95, mass, 1, mass,
                                   taken_at=when.isoformat(timespec="seconds"))

        sound(40, 100, 50)
        app.go("trends")
        trends.set_period("30")
        assert trends.empty_text == "No readings in this period."
        trends.ids.period.value = ""  # the choice "All"
        assert "Only one sounding" in trends.empty_text and trends.has_points
        app.home()

        sound(20, 70, 60)  # 10 MT moved to B, 20 MT used
        sound(10, 70, 160)
        sound(5, 60)  # B is not measured
        app.go("trends")
        assert trends.empty_text == "" and trends.grade == "HFO"
        assert trends.ids.consumed.value == "30.0" and trends.ids.received.value == "100.0"
        assert trends.ids.rate.value == "1.20"  # 30 MT in 20 + 5 days
        board, usage = trends.ids.board, trends.ids.usage
        assert [mark.value for mark in board.marks] == [150, 130, 230, 220]
        assert [mark.solid for mark in board.marks] == [True, True, True, False]
        assert [mark.value for mark in usage.marks] == pytest.approx([1, None, 2])
        rows = list(reversed(trends.ids.flows.children))
        assert [(row.tank_name, row.value_text) for row in rows] == [
            ("A", "40.00 MT"), ("B", "0.00 MT")
        ]
        rows[1].dispatch("on_release")
        assert [mark.value for mark in board.marks] == [50, 60, 160]
        board.selected = board.marks[-1]
        assert board.detail.startswith("160.00 MT")
        rows[1].dispatch("on_release")
        assert len(board.marks) == 4 and board.detail == ""
        app.home()
        app.go("history", tank_id=one)
        app.go("trends", tank_id=one)
        assert [mark.value for mark in board.marks] == [100, 70, 70, 60]

    def tap_on_a_chart_shows_the_value():
        """The page scrolls, so the tap reaches the chart through a ScrollView."""
        trends = screen("trends")
        board = trends.ids.board
        if trends.x != 0 or app.manager.transition.is_active or not board.texts:
            return RETRY
        if not tapped:
            for child in list(Window.children):  # dialogs left by other steps
                if child is not app.manager:
                    Window.remove_widget(child)
            x, y = board.to_window(board.right - 20, board.center_y)
            touch = Touch("test", 3, (x / Window.width, y / Window.height))
            EventLoop.post_dispatch_input("begin", touch)
            EventLoop.post_dispatch_input("end", touch)
            tapped.append(touch)
        if board.selected is None:
            return RETRY
        assert board.selected is board.marks[-1]
        assert board.detail.startswith("60.00 MT")
        app.home()

    def physical_keyboard_enters_a_reading():
        from bunkercalc.ui import dialogs

        def type_keys(*sequence, modifiers=()):
            for key in sequence:
                code, text = key if isinstance(key, tuple) else (ord(key), key)
                Window.dispatch("on_keyboard", code, 0, text, list(modifiers))

        if app.manager.transition.is_active:
            return RETRY
        tab, enter, delete, backspace, escape = (
            (code, None) for code in (9, 13, 127, 8, 27)
        )
        if app.manager.current == "home":
            ship = app.db.add_vessel("Keyboard")
            app.select_vessel(ship)
            tank = app.db.add_tank(ship, "K", app.db.fuel_by_code("HFO").id, mode=MODE_DIRECT)
            app.open_tank(tank)
            return RETRY
        calc = screen("tank")
        text = lambda key: calc.fields[key].text  # noqa: E731
        type_keys("1", (258, None), ",", "5", "7", backspace)  # 258: 2 of the number pad
        assert text("level") == "12.5"
        type_keys("-")
        assert text("level") == "12.5"  # a volume has no sign
        type_keys(tab, "-", "5")
        assert text("temp") == "-5"  # typed over the old value
        type_keys(delete, "2", "0")
        assert text("temp") == "20"
        type_keys((9, None), modifiers=["shift"])
        assert calc.active == "level"
        type_keys("c", modifiers=["ctrl"])
        dialogs.confirm("Question", "?", lambda: None)
        type_keys("9", enter)
        assert text("level") == "12.5" and app.manager.current == "tank"
        type_keys(escape)  # closes the dialog only
        assert app.manager.current == "tank"
        for child in list(Window.children):  # still fading out
            if child is not app.manager:
                Window.remove_widget(child)
        type_keys(enter)
        assert app.manager.current == "home"
        assert app.db.last_reading(calc.tank_id).volume == 12.5

    def file_is_exported():
        saved = tmp_path / "Documents" / "BunkerCalc" / "Keyboard.bunkercalc.json"
        if not saved.exists():
            if not exported:
                exported.append(True)
                screen("vessels").export(app.vessel_id)
            return RETRY
        assert '"Keyboard"' in saved.read_text(encoding="utf-8")

    def spent_update_limit_is_explained():
        from kivymd.uix.dialog import MDDialog

        settings = screen("settings")
        dialogs_open = lambda: sum(  # noqa: E731
            isinstance(child, MDDialog) for child in Window.children
        )
        before = dialogs_open()
        settings._checked(None, updater.RateLimited(), silent=True)
        assert settings.update_status == "" and dialogs_open() == before
        settings._checked(None, updater.RateLimited(), silent=False)
        assert "Try again in an hour" in settings.update_status
        assert dialogs_open() == before + 1

    steps = [
        touch_opens_a_tank,
        press_is_drawn_without_a_framebuffer,
        touched_tank_is_open,
        loading_cover_is_gone,
        home_cards_follow_the_vessel,
        bundled_vessel,
        update_is_noticed_once,
        fuels_filter_the_tanks,
        lube_oil_is_calculated_as_oil,
        text_in_dialogs_is_never_markup,
        same_reading_is_not_saved_by_accident,
        density_belongs_to_the_tank,
        level_field_swaps_to_ullage,
        saved_reading_is_shown_again,
        bad_input_is_reported,
        new_vessel_and_tank,
        direct_tank_and_other_screens,
        trends_follow_the_readings,
        tap_on_a_chart_shows_the_value,
        physical_keyboard_enters_a_reading,
        file_is_exported,
        spent_update_limit_is_explained,
    ]

    def run_step(_dt):
        step = steps[0]
        deadline[0] = deadline[0] or time.monotonic() + 10
        try:
            if step() is RETRY:
                assert time.monotonic() < deadline[0], f"{step.__name__} timed out"
                Clock.schedule_once(run_step, 0.02)
                return
            steps.pop(0)
            deadline[0] = 0.0
            done.append(step.__name__)
        except BaseException as exc:  # surface the failure after the loop ends
            done.append(exc)
            app.stop()
            return
        if steps:
            Clock.schedule_once(run_step, 0)
        else:
            Clock.schedule_once(lambda _dt: app.stop(), 0)

    Clock.schedule_once(run_step, 0)
    app.run()

    for item in done:
        if isinstance(item, BaseException):
            raise item
    assert len(done) == 22
