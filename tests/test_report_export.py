import csv
import io
from datetime import datetime
from pathlib import Path

import pytest

from bunkercalc.core.models import MODE_DIRECT
from bunkercalc.core.report_table import (
    COLUMNS,
    ReportDetails,
    make_report,
    parse_date,
)
from bunkercalc.data import report_export
from bunkercalc.data.db import Database

TITLES = [title for title, _, _ in COLUMNS]


@pytest.fixture
def report():
    db = Database()
    vessel = db.add_vessel("Тест Ship")
    hfo, mdo = db.fuel_by_code("HFO").id, db.fuel_by_code("MDO").id
    one = db.add_tank(vessel, "1P", hfo)
    db.add_tank(vessel, "2P", hfo, density=0.951)
    two = db.add_tank(vessel, "=3P", hfo)
    day = db.add_tank(vessel, "Serv DO", mdo, mode=MODE_DIRECT)
    db.add_reading(one, 114, 0, 45, 0.9482, 110.47, 0.9782, 102.345, "2026-12-19T08:00:00",
                   measured=40, measured_kind="ullage")
    db.add_reading(two, 50, 0, 40, 0.95, 20.0, 0.9818, 18.633, "2026-12-19T08:05:00")
    db.add_reading(day, None, 0, 25.5, 0.86, 12.0, 0.9917, 10.221, "2026-12-19T08:10:00")
    db.set_tank_density(one, 0.99)  # changed after the reading
    yield make_report("Тест Ship", db.overview(vessel), datetime(2026, 12, 19, 8, 30))
    db.close()


def test_rows_and_totals(report):
    hfo, mdo = report.groups
    one = hfo.rows[0]
    assert (one.sounding, one.ullage) == (114, 40)
    assert one.density == 0.9482  # the one the mass was calculated with
    assert one.volume15 == pytest.approx(110.47 * 0.9782)
    assert not hfo.rows[1].measured and hfo.rows[1].density == 0.951
    assert (mdo.rows[0].sounding, mdo.rows[0].ullage) == (None, None)
    assert hfo.totals.mass == pytest.approx(120.978)
    assert report.totals.mass == pytest.approx(131.199)
    assert report.totals.volume == pytest.approx(142.47)
    assert (report.totals.tanks_measured, report.totals.tanks_total) == (3, 4)
    assert "Even keel" in report.trim


def test_csv(report):
    data = report_export.to_csv(report)
    assert data.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert rows[0] == ["Bunker report", "Тест Ship"]
    start = rows.index(TITLES)
    first = dict(zip(TITLES, rows[start + 1]))
    assert first["Tank"] == "1P" and first["Ullage, cm"] == "40.0"
    assert first["Density 15 °C"] == "0.9482" and first["Mass, MT"] == "102.345"
    assert rows[start + 3][0] == "'=3P"  # not a formula
    end = next(i for i, row in enumerate(rows) if row and row[0].startswith("TOTAL"))
    assert rows[end][0] == "TOTAL (3 of 4 tanks)"
    assert rows[end][TITLES.index("Mass, MT")] == "131.199"
    assert len({len(row) for row in rows[start : end + 1]}) == 1
    assert not [row for row in rows if row and row[0] in ("Port", "Voyage")]
    assert rows[-1] == ["Signature", ""]


def test_xlsx(report):
    openpyxl = pytest.importorskip("openpyxl")
    sheet = openpyxl.load_workbook(io.BytesIO(report_export.to_xlsx(report))).active
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    start = rows.index(TITLES)
    mass = TITLES.index("Mass, MT")
    assert rows[start + 1][mass] == 102.345  # a number, not a text
    assert rows[start + 3][0] == "=3P"
    assert sheet.cell(row=start + 4, column=1).data_type == "s"
    total = next(row for row in rows if str(row[0]).startswith("TOTAL"))
    assert total[mass] == pytest.approx(131.199)


def test_pdf(report):
    pytest.importorskip("fpdf")
    fonts = None
    try:
        import importlib.util

        fonts = Path(importlib.util.find_spec("kivy").origin).parent / "data" / "fonts"
    except AttributeError:
        pytest.skip("Kivy with its fonts is not installed")
    data = report_export.to_pdf(report, str(fonts))
    assert data.startswith(b"%PDF") and len(data) > 5000


def test_report_without_readings():
    db = Database()
    vessel = db.add_vessel("V")
    db.add_tank(vessel, "1P", db.fuel_by_code("HFO").id)
    empty = make_report("V", db.overview(vessel))
    assert empty.totals.mass == 0 and empty.totals.tanks_measured == 0
    assert b"TOTAL (0 of 1 tanks)" in report_export.to_csv(empty)
    db.close()


@pytest.mark.parametrize("name", ["1P;=1+1", "1P\t=1+1", "1P\r\n=1+1", " =1+1", '1P";=1+1;"'])
@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_a_name_never_becomes_a_formula(name, delimiter):
    """Whatever separator the spreadsheet of the reader uses."""
    db = Database()
    vessel = db.add_vessel(name)
    fuel = db.save_fuel(name, name, 0.95, "#81C784")
    db.add_tank(vessel, name, fuel)
    text = report_export.to_csv(make_report(name, db.overview(vessel))).decode("utf-8-sig")
    cells = [c for row in csv.reader(io.StringIO(text), delimiter=delimiter) for c in row]
    assert not [c for c in cells if c.strip().strip('"').strip()[:1] in ("=", "+", "@")]
    db.close()


def test_details_are_optional_and_safe(report):
    from dataclasses import replace

    details = ReportDetails(port="Одеса", voyage="=12;=1+1", officer="A. Ivanenko")
    filled = replace(report, details=details)
    rows = list(csv.reader(io.StringIO(report_export.to_csv(filled).decode("utf-8-sig"))))
    assert ["Port", "Одеса"] in rows and ["Voyage", "'=12 =1+1"] in rows
    assert ["Chief Engineer / Officer in charge", "A. Ivanenko"] in rows
    openpyxl = pytest.importorskip("openpyxl")
    sheet = openpyxl.load_workbook(io.BytesIO(report_export.to_xlsx(filled))).active
    assert "Port: Одеса" in sheet["A2"].value
    values = [cell.value for row in sheet.iter_rows() for cell in row]
    assert "A. Ivanenko" in values and "Signature" in values


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2026-12-31 08:15", datetime(2026, 12, 31, 8, 15)),
        (" 2026-12-31 ", datetime(2026, 12, 31)),
        ("31.12.2026  08:15", datetime(2026, 12, 31, 8, 15)),
        ("31.12.2026", datetime(2026, 12, 31)),
        ("31.02.2026", None),
        ("tomorrow", None),
        ("", None),
    ],
)
def test_report_date(text, expected):
    assert parse_date(text) == expected


@pytest.mark.parametrize("tanks, pages", [(1, 1), (17, 1), (22, 1), (60, 3)])
def test_pdf_pages(tanks, pages):
    """A usual vessel fits on one sheet together with the signature."""
    pytest.importorskip("fpdf")
    kivy = pytest.importorskip("importlib.util").find_spec("kivy")
    if kivy is None:
        pytest.skip("Kivy with its fonts is not installed")
    db = Database()
    vessel = db.add_vessel("V")
    for number in range(tanks):
        code = "HFO" if number % 3 else "MDO"
        db.add_tank(vessel, f"T{number}", db.fuel_by_code(code).id)
    details = ReportDetails("P" * 80, "V" * 80, "O" * 80, "C" * 80)
    data = report_export.to_pdf(
        make_report("V" * 90, db.overview(vessel), details=details),
        str(Path(kivy.origin).parent / "data" / "fonts"),
    )
    assert data.count(b"/Type /Page\n") == pages
    db.close()
