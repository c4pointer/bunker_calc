import sqlite3

import pytest

from bunkercalc.core.calc import opposite_level
from bunkercalc.core.report import build_report, measured_note
from bunkercalc.core.vcf import CalculationError
from bunkercalc.data import vessel_io
from bunkercalc.data.db import MIGRATIONS, Database, StorageError


def test_sounding_is_height_minus_ullage():
    assert opposite_level(40, 150) == 110
    assert opposite_level(110, 150) == 40  # and back
    assert opposite_level(0, 150) == 150
    assert opposite_level(150, 150) == 0
    assert opposite_level(40.1, 154.3) == 114.2  # no binary noise


@pytest.mark.parametrize("value", [-1, 150.1, float("nan"), float("inf")])
def test_impossible_levels_are_rejected(value):
    with pytest.raises(CalculationError):
        opposite_level(value, 150)


@pytest.fixture
def tank():
    db = Database()
    vessel = db.add_vessel("V")
    fuel = db.fuel_by_code("HFO").id
    yield db, vessel, fuel, db.add_tank(vessel, "1P", fuel, height=160)
    db.close()


def test_height_and_input_kind_are_stored(tank):
    db, _vessel, fuel, tank_id = tank
    assert db.tank(tank_id).height == 160
    assert db.tank(tank_id).input_kind is None
    db.set_tank_input(tank_id, "ullage")
    db.update_tank(tank_id, "1P", fuel, "table", 0.95, height=155.5)
    assert (db.tank(tank_id).height, db.tank(tank_id).input_kind) == (155.5, "ullage")
    with pytest.raises(StorageError):
        db.set_tank_input(tank_id, "nonsense")


@pytest.mark.parametrize("height", [0, -5, "tall", float("inf")])
def test_bad_height_is_rejected(tank, height):
    db, _vessel, fuel, tank_id = tank
    with pytest.raises(StorageError):
        db.update_tank(tank_id, "1P", fuel, "table", 0.95, height=height)


def test_height_travels_with_the_vessel_file(tank):
    db, vessel, _fuel, _tank_id = tank
    data = vessel_io.loads(vessel_io.dumps(vessel_io.export_vessel(db, vessel)))
    copy = vessel_io.import_vessel(db, data)
    assert db.tanks(copy)[0].height == 160


def test_reading_keeps_the_measured_ullage(tank):
    db, vessel, _fuel, tank_id = tank
    db.add_reading(tank_id, 110, 0, 15, 0.95, 50, 1, 47, measured=40,
                   measured_kind="ullage")
    reading = db.last_reading(tank_id)
    assert reading.level == 110 and measured_note(reading) == "ullage 40 cm"
    report = build_report("V", db.overview(vessel), db.totals(vessel))
    assert "1P: 110 cm, ullage 40 cm, 15 C" in report


def test_database_of_the_first_version_is_upgraded(tmp_path):
    path = str(tmp_path / "v1.db")
    old = sqlite3.connect(path)
    old.executescript(MIGRATIONS[0] + "PRAGMA user_version = 1;")
    old.executescript(
        """
        INSERT INTO fuel VALUES (1, 'HFO', 'Heavy fuel oil', 0.95, '#F2A33A', 0);
        INSERT INTO vessel VALUES (1, 'V', 0, '2026-12-19');
        INSERT INTO tank VALUES (1, 1, '1P', 1, 'table', 'sounding', 0.95, NULL, 0);
        INSERT INTO reading VALUES
            (1, 1, '2026-12-19T10:00:00', 50, 0, 40, 0.95, 42.0, 0.98, 39.0);
        """
    )
    old.close()
    db = Database(path)
    assert db.tank(1).height is None and db.tank(1).input_kind is None
    reading = db.last_reading(1)
    assert (reading.level, reading.mass, reading.measured) == (50, 39.0, None)
    db.close()
