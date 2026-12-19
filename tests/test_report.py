from datetime import datetime

from bunkercalc.core.models import MODE_DIRECT
from bunkercalc.core.report import build_report, number, short_time, trimmed
from bunkercalc.data.db import Database


def test_number_formatting():
    assert number(12.3456, 2) == "12.35"
    assert number(None) == "-"
    assert number(-0.0001, 2) == "0.00"
    assert trimmed(45.0) == "45"
    assert trimmed(0.9500) == "0.95"
    assert trimmed(12.50, 2) == "12.5"
    assert trimmed(0.0) == "0"
    assert trimmed(240.17, 0) == "240"
    assert trimmed(1000, 0) == "1000"
    assert trimmed(99.6, 0) == "100"
    assert trimmed(-20.0, 1) == "-20"
    assert trimmed(0.4, 0) == "0"
    assert short_time("2026-12-19T14:05:00") == "19 Dec 14:05"
    assert short_time("garbage") == ""


def test_report_lists_tanks_by_fuel():
    db = Database()
    vessel = db.add_vessel("Test Ship")
    hfo = db.fuel_by_code("HFO").id
    mdo = db.fuel_by_code("MDO").id
    one = db.add_tank(vessel, "1P", hfo)
    db.add_tank(vessel, "2P", hfo)
    service = db.add_tank(vessel, "Serv DO", mdo, mode=MODE_DIRECT)
    db.add_reading(one, 45.0, 0, 40, 0.9482, 100.0, 0.9824, 93.045)
    db.add_reading(service, None, 0, 25.5, 0.86, 12.0, 0.9917, 10.221)

    text = build_report(
        "Test Ship", db.overview(vessel), db.totals(vessel), datetime(2026, 12, 19, 8, 30)
    )
    assert text.splitlines()[:2] == ["Test Ship - bunker report", "19 Dec 2026 08:30"]
    assert "HFO: 93.045 MT / 100.000 m3 (1 of 2 tanks)" in text
    assert "  1P: 45 cm, 40 C, 0.9482, 100.000 m3, 93.045 MT" in text
    assert "  2P: not measured" in text
    assert "MDO: 10.221 MT / 12.000 m3 (1 of 1 tanks)" in text
    assert "  Serv DO: 25.5 C, 0.8600, 12.000 m3, 10.221 MT" in text
    assert text.index("HFO:") < text.index("MDO:")
    db.close()


def test_empty_report():
    assert "No tanks yet." in build_report("Empty", [], [])
