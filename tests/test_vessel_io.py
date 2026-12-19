import sqlite3
from pathlib import Path

import pytest

from bunkercalc.core.calc import measure
from bunkercalc.core.models import MODE_DIRECT, MODE_TABLE
from bunkercalc.data import vessel_io
from bunkercalc.data.db import Database

LEGACY = Path(__file__).parent / "fixtures" / "legacy"


@pytest.fixture
def db():
    database = Database()
    yield database
    database.close()


def vessel_named(db, name):
    return next(vessel for vessel in db.vessels() if vessel.name == name)


def test_bundled_vessels_are_seeded_once(db):
    assert vessel_io.seed_defaults(db) == 2
    assert [vessel.name for vessel in db.vessels()] == ["Viking Ocean", "Viking Sea"]
    assert vessel_io.seed_defaults(db) == 0
    assert len(db.vessels()) == 2


def test_deleted_bundled_vessels_do_not_come_back(db):
    vessel_io.seed_defaults(db)
    for vessel in db.vessels():
        db.delete_vessel(vessel.id)
    assert vessel_io.seed_defaults(db) == 0
    assert db.vessels() == []


@pytest.mark.parametrize(
    "vessel_name, legacy_file",
    [("Viking Ocean", "viking_ocean.db"), ("Viking Sea", "viking_sea.db")],
)
def test_seeded_vessel_matches_legacy_database(db, vessel_name, legacy_file):
    """Every row of the 1.x database gives the same volume in the new storage."""
    vessel_io.seed_defaults(db)
    vessel = vessel_named(db, vessel_name)
    old = sqlite3.connect(LEGACY / legacy_file)
    checked = 0
    for tank in db.tanks(vessel.id):
        if tank.mode != MODE_TABLE:
            continue
        table = db.table(tank.id)
        for level, volume in old.execute(
            f'SELECT sound_id, volume FROM "{tank.name}"'
        ):
            assert table.lookup(level).volume == volume
            checked += 1
    old.close()
    assert checked > 2000


def test_legacy_fuel_kinds_and_modes(db):
    vessel_io.seed_defaults(db)
    ocean = vessel_named(db, "Viking Ocean")
    by_name = {status.tank.name: status for status in db.overview(ocean.id)}
    assert len(by_name) == 17
    assert by_name["1P"].fuel.code == "HFO"
    assert by_name["1S"].fuel.code == "MDO"
    assert by_name["ServDO"].fuel.code == "MDO"
    assert by_name["ServDO"].tank.mode == MODE_DIRECT
    assert by_name["SettlPort"].tank.mode == MODE_DIRECT
    assert by_name["2P"].tank.density == 0.9507
    assert by_name["1S"].tank.density == 0.86


def test_junk_tanks_left_out_of_viking_sea(db):
    vessel_io.seed_defaults(db)
    sea = vessel_named(db, "Viking Sea")
    names = {tank.name for tank in db.tanks(sea.id)}
    assert not names & {"tutut", "23", "40Port"}


def test_export_import_roundtrip(db):
    vessel_io.seed_defaults(db)
    ocean = vessel_named(db, "Viking Ocean")
    text = vessel_io.dumps(vessel_io.export_vessel(db, ocean.id))

    other = Database()
    copy_id = vessel_io.import_vessel(other, vessel_io.loads(text))
    assert other.vessel(copy_id).name == "Viking Ocean"
    original = db.tanks(ocean.id)
    copied = other.tanks(copy_id)
    assert [t.name for t in copied] == [t.name for t in original]
    for a, b in zip(original, copied):
        assert (a.mode, a.density, a.level_kind) == (b.mode, b.density, b.level_kind)
        table_a, table_b = db.table(a.id), other.table(b.id)
        assert (table_a is None) == (table_b is None)
        if table_a:
            assert table_a.rows() == table_b.rows()
    other.close()


def test_import_twice_gets_new_name(db):
    vessel_io.seed_defaults(db)
    ocean = vessel_named(db, "Viking Ocean")
    data = vessel_io.export_vessel(db, ocean.id)
    copy_id = vessel_io.import_vessel(db, data)
    assert db.vessel(copy_id).name == "Viking Ocean (2)"


def test_import_creates_unknown_fuel_grades(db):
    data = {
        "format": vessel_io.FORMAT_NAME,
        "version": 1,
        "name": "Tanker",
        "fuels": [
            {"code": "VLSFO", "name": "VLSFO 0.5%", "density": 0.93, "color": "#81C784"}
        ],
        "tanks": [
            {
                "name": "1C",
                "fuel": "VLSFO",
                "mode": "table",
                "density": 0.93,
                "table": [
                    {"trim": 0, "levels": [0, 100], "volumes": [0, 50]},
                    {"trim": 1, "levels": [0, 100], "volumes": [0, 60]},
                ],
            },
        ],
    }
    vessel_id = vessel_io.import_vessel(db, data)
    assert db.fuel_by_code("VLSFO").name == "VLSFO 0.5%"
    tank = db.tanks(vessel_id)[0]
    table = db.table(tank.id)
    assert table.trims == (0.0, 1.0)
    assert measure(MODE_TABLE, table, 50, 15, 0.93, trim=0.5).volume == pytest.approx(27.5)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        '{"format": "other"}',
        '{"format": "bunkercalc.vessel", "version": 99, "tanks": []}',
        '{"format": "bunkercalc.vessel", "version": 1}',
        '{"format": "bunkercalc.vessel", "version": "x", "tanks": []}',
    ],
)
def test_bad_files_rejected(text):
    with pytest.raises(vessel_io.VesselFileError):
        vessel_io.loads(text)


def test_malformed_tank_rolls_the_vessel_back(db):
    data = {
        "format": vessel_io.FORMAT_NAME,
        "version": 1,
        "name": "Broken",
        "tanks": [{"name": "ok", "density": 0.95}, {"name": "bad"}],
    }
    with pytest.raises(vessel_io.VesselFileError):
        vessel_io.import_vessel(db, data)
    assert db.vessels() == []


def test_read_legacy_db_rejects_other_files(tmp_path):
    path = tmp_path / "x.db"
    path.write_text("not a database")
    with pytest.raises(vessel_io.VesselFileError):
        vessel_io.read_legacy_db(str(path), "X")


def test_non_object_tank_rolls_the_vessel_back(db):
    data = {"format": vessel_io.FORMAT_NAME, "version": 1, "name": "Broken",
            "tanks": ["not a tank"]}
    with pytest.raises(vessel_io.VesselFileError):
        vessel_io.import_vessel(db, data)
    assert db.vessels() == []


@pytest.mark.parametrize(
    "fuel, tank",
    [
        ({"code": "ZZ", "color": "not a colour"}, {}),
        ({"code": "ZZ", "color": ["#000000"]}, {}),
        ({"code": "ZZ", "density": "heavy"}, {}),
        ({}, {"capacity": "big"}),
        ({}, {"capacity": -5}),
        ({}, {"capacity": float("inf")}),
        ({}, {"density": float("nan")}),
    ],
)
def test_hostile_values_are_rejected_and_rolled_back(db, fuel, tank):
    """A bad colour or capacity must never reach the database."""
    item = {"name": "T", "fuel": fuel.get("code", "HFO"), "mode": "direct",
            "density": 0.95}
    item.update(tank)
    data = {"format": vessel_io.FORMAT_NAME, "version": 1, "name": "Hostile",
            "fuels": [fuel] if fuel else [], "tanks": [item]}
    # StorageError and VesselFileError are both ValueErrors meant for the user.
    with pytest.raises(ValueError):
        vessel_io.import_vessel(db, data)
    assert db.vessels() == []
    assert all(fuel.color.startswith("#") for fuel in db.fuels())
