"""Files from other people must neither break the app nor falsify figures."""

import io
import json
import sqlite3
import time
import zipfile

import pytest

from bunkercalc.data import vessel_io
from bunkercalc.data.db import MAX_NAME, MAX_TANKS, Database, StorageError, clean_name
from bunkercalc.data.table_import import (
    DECIMAL,
    THOUSANDS,
    TableImportError,
    parse_bytes,
    parse_text,
    table_to_csv,
)


@pytest.fixture
def db():
    database = Database()
    yield database
    database.close()


def vessel(**tank):
    base = {"name": "1P", "fuel": "HFO", "density": 0.95,
            "table": [{"trim": 0, "levels": [0, 10], "volumes": [0, 5]}]}
    base.update(tank)
    return {"format": vessel_io.FORMAT_NAME, "version": 1, "name": "V", "tanks": [base]}


def curve(levels, volumes, trim=0):
    return [{"trim": trim, "levels": levels, "volumes": volumes}]


@pytest.mark.parametrize(
    "data",
    [
        vessel(name="N" * 20_000),
        vessel(name="a\u202eb" * 40),
        vessel(name=None),
        vessel(name=["x"]),
        vessel(fuel="F" * 500),
        vessel(table=curve([0, 10], [0, -5])),
        vessel(table=curve([0, 10], [0, float("inf")])),
        vessel(table=curve([0, 10, 20, 30], [0, 5])),
        vessel(table=curve([0, 10, 10], [0, 5, 6])),
        vessel(table=curve([0, 10], ["0", "5"])),
        vessel(table=curve([0, 10], [0, 10**400])),
        vessel(table={"levels": []}),
        vessel(table=[None]),
        vessel(density="0.95"),
        vessel(density=True),
        {**vessel(), "fuels": {"a": 1}},
        {**vessel(), "name": "N" * 20_000},
        {**vessel(), "tanks": [{"name": f"T{i}", "density": 0.95} for i in range(MAX_TANKS + 1)]},
        {**vessel(), "tanks": [vessel()["tanks"][0]] * 2},
    ],
)
def test_bad_vessels_change_nothing(db, data):
    with pytest.raises(ValueError):
        vessel_io.import_vessel(db, data)
    assert db.vessels() == [] and len(db.fuels()) == 2


def test_failed_import_leaves_no_fuel_behind(db):
    data = vessel(fuel="NEW1")
    data["tanks"].append({"name": "2P", "fuel": "NEW2", "density": 5.0})
    with pytest.raises(ValueError):
        vessel_io.import_vessel(db, data)
    assert [fuel.code for fuel in db.fuels()] == ["HFO", "MDO"]


@pytest.mark.parametrize("extra", [{"fuels": None}, {"warnings": None}])
def test_harmless_gaps_are_accepted(db, extra):
    assert vessel_io.import_vessel(db, {**vessel(), **extra})


def test_summary_warns_about_odd_tables():
    data = vessel(table=curve([0, 10, 20, 30], [0, 5, 3, 9]))
    data["tanks"].append({"name": "2P", "density": 0.95})
    summary = vessel_io.check_vessel(data)
    assert (summary.name, summary.tanks, summary.rows) == ("V", 2, 4)
    assert len(summary.warnings) == 2


@pytest.mark.parametrize(
    "text", ['{"format": "bunkercalc.vessel", "version": Infinity, "tanks": []}', "[" * 100_000]
)
def test_strange_json_is_refused(text):
    with pytest.raises(vessel_io.VesselFileError):
        vessel_io.loads(text)


def test_names_are_cleaned():
    assert clean_name("  No.1\n HFO\t(P) ", "Name") == "No.1 HFO (P)"
    assert clean_name("ab\u202ecd\x07", "Name") == "abcd"
    with pytest.raises(StorageError):
        clean_name("x" * (MAX_NAME + 1), "Name")
    with pytest.raises(StorageError):
        clean_name("\u200b", "Name")


def test_nested_transactions_are_one(db):
    with pytest.raises(RuntimeError):
        with db.transaction():
            db.add_vessel("A")
            db.set_setting("x", "1")
            raise RuntimeError
    assert db.vessels() == [] and db.get_setting("x") is None
    db.add_vessel("B")
    assert [item.name for item in db.vessels()] == ["B"]


# -- old databases -----------------------------------------------------------


def legacy(path, script):
    conn = sqlite3.connect(path)
    conn.executescript(script)
    conn.close()
    return str(path)


TANK = 'CREATE TABLE "1P" (sound_id INT, volume FLOAT, density FLOAT{extra});'
ROWS = 'INSERT INTO "1P" (sound_id, volume, density) VALUES (0, 1, {d}), (1, 2, {d});'


def test_missing_density_is_reported(tmp_path):
    path = legacy(tmp_path / "a.db", TANK.format(extra="") + ROWS.format(d=0))
    data = vessel_io.read_legacy_db(path, "V")
    assert data["tanks"][0]["density"] == 0.95
    assert "1P has no density" in vessel_io.check_vessel(data).warnings[0]


@pytest.mark.parametrize(
    "script",
    [
        TANK.format(extra=", big GENERATED ALWAYS AS (zeroblob(100000000))"),
        TANK.format(extra=", big AS (zeroblob(100000000))"),
        TANK.format(extra="") + 'CREATE VIEW v AS SELECT * FROM "1P";',
        'CREATE TABLE "1P" (sound_id, volume);INSERT INTO "1P" VALUES ("x", "y"), (1, 2);',
    ],
)
def test_database_with_foreign_parts_is_refused(tmp_path, script):
    with pytest.raises(vessel_io.VesselFileError):
        vessel_io.import_vessel(
            Database(), vessel_io.read_legacy_db(legacy(tmp_path / "b.db", script), "V")
        )


# -- tables --------------------------------------------------------------------


def volumes(parsed):
    return [volume for _, _, volume in parsed.rows]


def test_thousands_are_recognised():
    quoted = parse_text('Sounding cm,Volume m3\n0,900.5\n10,"1,000.5"\n20,"1,100.5"\n')
    assert volumes(quoted) == [900.5, 1000.5, 1100.5]
    steady = parse_text("Sounding cm;Volume m3\n0;800\n10;900\n20;1,000\n30;1,100\n")
    assert volumes(steady) == [800, 900, 1000, 1100]
    assert steady.separator == "," and steady.separator_is == THOUSANDS
    assert not steady.ambiguous
    millions = parse_text("Sounding cm;Volume l\n0;1.200.000\n10;1.300.000\n")
    assert volumes(millions) == [1200, 1300]


def test_decimal_commas_stay_decimal():
    parsed = parse_text("Sounding cm;Volume m3\n0;0,529\n1;0,795\n2;1,062\n")
    assert volumes(parsed) == [0.529, 0.795, 1.062] and not parsed.ambiguous


def test_doubtful_comma_needs_a_decision():
    text = "Sounding cm;Volume m3\n0;1,234\n10;2,345\n20;3,456\n"
    parsed = parse_text(text)
    assert parsed.ambiguous and parsed.separator == ","
    for meaning, first in ((DECIMAL, 1.234), (THOUSANDS, 1234)):
        decided = parse_bytes(text.encode(), "t.csv", None, meaning)
        assert volumes(decided)[0] == first and not decided.ambiguous


def test_three_decimals_with_a_dot_are_normal():
    parsed = parse_text("Sounding cm;Volume m3\n0;1.062\n1;1.329\n2;1.595\n")
    assert volumes(parsed) == [1.062, 1.329, 1.595] and not parsed.ambiguous


@pytest.mark.parametrize("unit", ["ft3", "cu ft", "cubic feet", "bbl", "gallons"])
def test_foreign_volume_units_are_refused(unit):
    with pytest.raises(TableImportError, match="convert"):
        parse_text(f"Sounding cm;Volume {unit}\n0;1\n10;2\n")


def test_missing_level_unit_is_mentioned():
    assert any("no unit" in text for text in parse_text("a;b\n0;1\n10;2\n").warnings)


def test_exported_table_keeps_every_digit():
    parsed = parse_text("Sounding cm;Volume m3\n0;1234.567\n0.125;12345.678\n")
    assert parse_text(table_to_csv(parsed.table)).rows == parsed.rows


def quick(function):
    start = time.monotonic()
    try:
        function()
    except TableImportError:
        pass
    assert time.monotonic() - start < 3


def test_repeated_header_words_take_no_time():
    quick(lambda: parse_text("trim" * 16_000 + ";v\n0;1\n10;2\n"))


def test_wide_workbook_stays_small():
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    for row in range(1, 301):
        book.active.cell(row=row, column=1, value=row)
        book.active.cell(row=row, column=2, value=row * 2)
        book.active.cell(row=row, column=16384, value=1)
    out = io.BytesIO()
    book.save(out)
    quick(lambda: parse_bytes(out.getvalue(), "wide.xlsx"))


def test_zip_bomb_is_refused():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"0" * 70_000_000)
    with pytest.raises(TableImportError, match="too large"):
        parse_bytes(out.getvalue(), "bomb.xlsx")


@pytest.mark.parametrize(
    "data", [b"\xff\xfea", b"a;b\n1;" + b"9" * 200_000 + b"\n2;3\n", b"PK\x03\x04junk", b"\0" * 50]
)
def test_broken_files_give_a_message(data):
    with pytest.raises(TableImportError):
        parse_bytes(data, "x.csv")


def test_many_trims_take_no_time():
    levels = [0, 1]
    curves = [{"trim": i / 1000, "levels": levels, "volumes": [1, 2]} for i in range(20_000)]
    start = time.monotonic()
    with pytest.raises(vessel_io.VesselFileError, match="trims"):
        vessel_io.check_vessel(vessel(table=curves))
    wide = ";".join(f"Trim {i / 10}" for i in range(1, 60))
    rows = "\n".join(f"{level};" + ";".join(["5"] * 59) for level in range(3000))
    parse_text(f"Sounding cm;{wide}\n{rows}\n")
    assert time.monotonic() - start < 5


@pytest.mark.parametrize("index", ["xl/workbook.xml", "xl/elsewhere.xml"])
@pytest.mark.parametrize("copies, reason", [(50, "several times"), (500, "more than")])
def test_sheets_sharing_one_part_are_refused(copies, reason, index):
    """A small file can list the same big sheet again and again."""
    openpyxl = pytest.importorskip("openpyxl")
    import re

    book = openpyxl.Workbook()
    for row in range(1, 5001):
        book.active.append([row, row * 2])
    plain = io.BytesIO()
    book.save(plain)
    bomb = io.BytesIO()
    with zipfile.ZipFile(plain) as old, zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "xl/workbook.xml":
                sheet = re.search(rb"<sheet [^>]*/>", data)[0]
                more = b"".join(
                    sheet.replace(b'name="Sheet"', b'name="S%d"' % i).replace(
                        b'sheetId="1"', b'sheetId="%d"' % (i + 2)
                    )
                    for i in range(copies)
                )
                data = data.replace(sheet, sheet + more)
            # The list of sheets may have any name; the manifest tells which.
            data = data.replace(b"/xl/workbook.xml", b"/" + index.encode())
            name = name.replace("xl/workbook.xml", index).replace(
                "xl/_rels/workbook.xml.rels", "xl/_rels/" + index[3:] + ".rels"
            )
            new.writestr(name, data)
    start = time.monotonic()
    with pytest.raises(TableImportError, match=reason):
        parse_bytes(bomb.getvalue(), "b.xlsx")
    assert time.monotonic() - start < 1  # before anything is read
    assert len(parse_bytes(plain.getvalue(), "a.xlsx").rows) == 5000


def test_several_ordinary_sheets_are_fine():
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    book.active.append(["Cover"])
    for number in range(20):
        sheet = book.create_sheet(f"Tank {number}")
        for row in ((0, 1), (10, 5 + number), (20, 30 + number)):
            sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    assert len(parse_bytes(out.getvalue(), "book.xlsx").rows) == 3


def test_oversized_index_is_refused():
    openpyxl = pytest.importorskip("openpyxl")
    plain, big = io.BytesIO(), io.BytesIO()
    openpyxl.Workbook().save(plain)
    with zipfile.ZipFile(plain) as old, zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            padding = b"<sheet " * 300_000 if name == "xl/workbook.xml" else b""
            new.writestr(name, old.read(name) + padding)
    start = time.monotonic()
    with pytest.raises(TableImportError, match="too large"):
        parse_bytes(big.getvalue(), "i.xlsx")
    assert time.monotonic() - start < 1


def test_charts_and_names_are_not_even_read():
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.chart import LineChart, Reference

    book = openpyxl.Workbook()
    for row in ((0, 1), (10, 5), (20, 30)):
        book.active.append(row)
    book.active.print_title_rows = "1:1"  # stored as a named range
    chart = LineChart()
    chart.add_data(Reference(book.active, min_col=2, min_row=1, max_row=3))
    book.create_chartsheet("Curve").add_chart(chart)
    plain, broken = io.BytesIO(), io.BytesIO()
    book.save(plain)
    assert len(parse_bytes(plain.getvalue(), "c.xlsx").rows) == 3
    replaced = []
    with zipfile.ZipFile(plain) as old, zipfile.ZipFile(broken, "w") as new:
        for name in old.namelist():
            hidden = any(part in name for part in ("chartsheets/", "drawings/", "charts/"))
            replaced += [name] * hidden
            new.writestr(name, b"not xml" if hidden else old.read(name))
    assert len(replaced) >= 3
    assert len(parse_bytes(broken.getvalue(), "c.xlsx").rows) == 3


def test_old_database_rows_may_have_any_order(tmp_path):
    script = TANK.format(extra="") + (
        'INSERT INTO "1P" VALUES (20, 9, 0.95), (0, 1, 0.95), (10, 5, 0.95);'
    )
    data = vessel_io.read_legacy_db(legacy(tmp_path / "o.db", script), "V")
    assert data["tanks"][0]["table"][0]["levels"] == [0, 10, 20]


def test_long_cells_cost_nothing():
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    for row in range(2000):
        book.active.append([row, row * 2, " 1" * 16_000])
    out = io.BytesIO()
    book.save(out)
    quick(lambda: parse_bytes(out.getvalue(), "long.xlsx"))


def test_old_database_is_not_read_beyond_its_figures(tmp_path):
    big = TANK.format(extra=", note BLOB") + ROWS.format(d=0.95)
    path = legacy(tmp_path / "c.db", big + 'UPDATE "1P" SET note = zeroblob(9000);')
    assert len(vessel_io.read_legacy_db(path, "V")["tanks"]) == 1  # not even looked at
    path = legacy(tmp_path / "d.db", TANK.format(extra="") + 'INSERT INTO "1P" VALUES (0, zeroblob(5000000), 1), (1, 2, 1);')
    with pytest.raises(vessel_io.VesselFileError):
        vessel_io.read_legacy_db(path, "V")


# -- readings ------------------------------------------------------------------


def test_report_keeps_the_circumstances_of_a_reading(db):
    from datetime import datetime

    from bunkercalc.core.report import build_report
    from bunkercalc.core.report_table import make_report

    ship = db.add_vessel("V")
    hfo, mdo = db.fuel_by_code("HFO").id, db.fuel_by_code("MDO").id
    tank = db.add_tank(ship, "1P", hfo)
    db.add_reading(tank, 110, 1.0, 15, 0.95, 50, 1, 47, "2026-01-05T08:00:00", trim_entered=3.0)
    db.update_tank(tank, "1P", mdo, "table", 0.95, "ullage")
    when = datetime(2026, 12, 19, 8)
    report = make_report("V", db.overview(ship), when)
    row = report.groups[0].rows[0]
    assert (row.sounding, row.ullage) == (110, None)  # not relabelled
    notes = " | ".join(report.notes)
    assert "trim 3 m is outside" in notes and "calculated with 1 m" in notes
    assert "measured as HFO" in notes and "more than 24 h" in notes
    text = build_report("V", db.overview(ship), db.totals(ship), when)
    assert "05 Jan 08:00" in text and "more than 24 h" in text


def test_fresh_reading_needs_no_note(db):
    from datetime import datetime, timedelta

    from bunkercalc.core.report_table import make_report

    ship = db.add_vessel("V")
    tank = db.add_tank(ship, "1P", db.fuel_by_code("HFO").id)
    db.add_reading(tank, 10, 0, 15, 0.95, 5, 1, 4.7)
    assert make_report("V", db.overview(ship), datetime.now()).notes == ()
    early = make_report("V", db.overview(ship), datetime.now() - timedelta(days=2))
    assert "after the report date" in early.notes[0]
    json.dumps(early.notes)
