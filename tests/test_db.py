import pytest

from bunkercalc.core.models import MODE_DIRECT, MODE_TABLE
from bunkercalc.data.db import Database, StorageError


@pytest.fixture
def db():
    database = Database()
    yield database
    database.close()


@pytest.fixture
def vessel(db):
    return db.add_vessel("Test Vessel")


def hfo(db):
    return db.fuel_by_code("HFO").id


def test_default_fuels(db):
    assert [fuel.code for fuel in db.fuels()] == ["HFO", "MDO"]


def test_migrations_are_applied_once(tmp_path):
    path = str(tmp_path / "bunker.db")
    first = Database(path)
    first.add_vessel("A")
    first.close()
    second = Database(path)
    assert [vessel.name for vessel in second.vessels()] == ["A"]
    assert len(second.fuels()) == 2
    second.close()


def test_vessel_names_are_unique_ignoring_case(db, vessel):
    with pytest.raises(StorageError):
        db.add_vessel("test vessel")
    assert db.unique_vessel_name("Test Vessel") == "Test Vessel (2)"
    assert db.unique_vessel_name("Other") == "Other"


def test_blank_names_rejected(db, vessel):
    with pytest.raises(StorageError):
        db.add_vessel("   ")
    with pytest.raises(StorageError):
        db.add_tank(vessel, " ", hfo(db))


@pytest.mark.parametrize(
    "name", ["b.db", "d'Artagnan", 'say "hi"', "a'); -- comment", "Tank #1 (aft)"]
)
def test_awkward_names_are_stored_verbatim(db, name):
    """Version 1.x built SQL from names and broke on quotes and '.db'."""
    vessel_id = db.add_vessel(name)
    tank_id = db.add_tank(vessel_id, name, hfo(db))
    assert db.vessel(vessel_id).name == name
    assert db.tank(tank_id).name == name
    assert len(db.tanks(vessel_id)) == 1


def test_tank_takes_density_from_fuel(db, vessel):
    tank_id = db.add_tank(vessel, "1P", hfo(db))
    assert db.tank(tank_id).density == db.fuel_by_code("HFO").density


def test_duplicate_tank_rejected(db, vessel):
    db.add_tank(vessel, "1P", hfo(db))
    with pytest.raises(StorageError):
        db.add_tank(vessel, "1p", hfo(db))


def test_table_roundtrip_and_capacity(db, vessel):
    tank_id = db.add_tank(vessel, "1P", hfo(db))
    assert db.table(tank_id) is None
    db.set_table(tank_id, [(0, 0, 1.0), (0, 10, 5.0), (0, 20, 9.5)])
    table = db.table(tank_id)
    assert table.lookup(5).volume == pytest.approx(3.0)
    assert db.tank_capacity(db.tank(tank_id)) == 9.5
    # Reading back from disk (not from the in-memory cache) gives the same.
    db._tables.clear()
    assert db.table(tank_id).row_count == 3


def test_set_table_replaces_rows(db, vessel):
    tank_id = db.add_tank(vessel, "1P", hfo(db))
    db.set_table(tank_id, [(0, 0, 1.0), (0, 10, 5.0)])
    db.set_table(tank_id, [(0, 0, 2.0), (0, 50, 8.0)])
    assert db.table(tank_id).rows() == [(0.0, 0.0, 2.0), (0.0, 50.0, 8.0)]


def test_readings_and_totals(db, vessel):
    hfo_id = hfo(db)
    mdo_id = db.fuel_by_code("MDO").id
    one = db.add_tank(vessel, "1P", hfo_id)
    two = db.add_tank(vessel, "2P", hfo_id)
    db.add_tank(vessel, "3P", hfo_id)
    diesel = db.add_tank(vessel, "DO", mdo_id, mode=MODE_DIRECT)
    db.add_reading(one, 10, 0, 40, 0.95, 100.0, 0.98, 90.0)
    db.add_reading(one, 12, 0, 40, 0.95, 120.0, 0.98, 110.0)  # newer wins
    db.add_reading(two, 5, 0, 40, 0.95, 30.0, 0.98, 27.5)
    db.add_reading(diesel, None, 0, 20, 0.86, 12.0, 0.99, 10.0)

    assert db.last_reading(one).volume == 120.0
    totals = {total.fuel.code: total for total in db.totals(vessel)}
    assert totals["HFO"].volume == pytest.approx(150.0)
    assert totals["HFO"].mass == pytest.approx(137.5)
    assert (totals["HFO"].tanks_measured, totals["HFO"].tanks_total) == (2, 3)
    assert totals["MDO"].mass == pytest.approx(10.0)


def test_totals_do_not_mix_vessels(db, vessel):
    other = db.add_vessel("Other")
    tank_a = db.add_tank(vessel, "1P", hfo(db))
    tank_b = db.add_tank(other, "1P", hfo(db))
    db.add_reading(tank_a, 1, 0, 15, 0.95, 10.0, 1.0, 9.5)
    db.add_reading(tank_b, 1, 0, 15, 0.95, 70.0, 1.0, 66.0)
    assert db.totals(vessel)[0].volume == 10.0
    assert db.totals(other)[0].volume == 70.0


def test_overview_fill_ratio(db, vessel):
    tank_id = db.add_tank(vessel, "1P", hfo(db))
    db.set_table(tank_id, [(0, 0, 0.0), (0, 100, 200.0)])
    assert db.overview(vessel)[0].fill_ratio is None
    db.add_reading(tank_id, 25, 0, 15, 0.95, 50.0, 1.0, 47.4)
    status = db.overview(vessel)[0]
    assert status.capacity == 200.0
    assert status.fill_ratio == pytest.approx(0.25)


def test_delete_vessel_cascades(db, vessel):
    tank_id = db.add_tank(vessel, "1P", hfo(db))
    db.set_table(tank_id, [(0, 0, 0.0), (0, 100, 200.0)])
    db.add_reading(tank_id, 25, 0, 15, 0.95, 50.0, 1.0, 47.4)
    db.delete_vessel(vessel)
    assert db.vessels() == []
    assert db.tank(tank_id) is None
    assert db.table(tank_id) is None
    assert db.readings(tank_id) == []


def test_fuel_in_use_cannot_be_deleted(db, vessel):
    fuel_id = db.save_fuel("VLSFO", "Very low sulphur fuel oil", 0.92, "#81C784")
    tank_id = db.add_tank(vessel, "1P", fuel_id)
    with pytest.raises(StorageError):
        db.delete_fuel(fuel_id)
    db.delete_tank(tank_id)
    db.delete_fuel(fuel_id)
    assert db.fuel_by_code("VLSFO") is None


def test_fuel_validation(db):
    with pytest.raises(StorageError):
        db.save_fuel("hfo", "dup", 0.95, "#000000")
    with pytest.raises(StorageError):
        db.save_fuel("LNG", "too light", 0.45, "#000000")
    with pytest.raises(StorageError):
        db.save_fuel("X", "heavier than the VCF table covers", 1.08, "#000000")


def test_last_fuel_grade_cannot_be_deleted(db):
    first, second = db.fuels()
    db.delete_fuel(first.id)
    with pytest.raises(StorageError):
        db.delete_fuel(second.id)
    assert len(db.fuels()) == 1


def test_fuel_grades_are_restored_if_missing(tmp_path):
    path = str(tmp_path / "bunker.db")
    first = Database(path)
    first._conn.execute("DELETE FROM fuel")
    first._conn.commit()
    first.close()
    assert len(Database(path).fuels()) == 2


def test_move_tank(db, vessel):
    ids = [db.add_tank(vessel, name, hfo(db)) for name in ("A", "B", "C")]
    db.move_tank(ids[2], -2)
    assert [tank.name for tank in db.tanks(vessel)] == ["C", "A", "B"]
    db.move_tank(ids[2], 5)
    assert [tank.name for tank in db.tanks(vessel)] == ["A", "B", "C"]


def test_settings(db):
    assert db.get_setting("theme", "Dark") == "Dark"
    db.set_setting("theme", "Light")
    db.set_setting("theme", "Dark")
    assert db.get_setting("theme") == "Dark"


def test_update_tank(db, vessel):
    tank_id = db.add_tank(vessel, "1P", hfo(db))
    db.update_tank(tank_id, "Service", hfo(db), MODE_DIRECT, 0.9455, capacity=60)
    tank = db.tank(tank_id)
    assert (tank.name, tank.mode, tank.density, tank.capacity) == (
        "Service", MODE_DIRECT, 0.9455, 60,
    )
    assert db.tank_capacity(tank) == 60
    with pytest.raises(StorageError):
        db.update_tank(tank_id, "Service", hfo(db), MODE_TABLE, 5.0)


def test_lube_oil_is_kept_with_its_kind(db, vessel):
    from bunkercalc.core.report_table import make_report
    from bunkercalc.data import vessel_io

    oil = db.save_fuel("LO", "Lubricating oil", 0.9, "#BA68C8", product="lube")
    db.add_tank(vessel, "LO storage", oil)
    assert db.fuel(oil).product == "lube" and db.fuel_by_code("HFO").product == "fuel"
    with pytest.raises(StorageError):
        db.save_fuel("X", "X", 0.9, "#BA68C8", product="water")
    with pytest.raises(StorageError):
        db.add_tank(vessel, "T", oil, density=0.7)  # possible for a fuel only
    assert "54D" in make_report("V", db.overview(vessel)).method
    other = Database()
    vessel_io.import_vessel(other, vessel_io.export_vessel(db, vessel))
    assert other.fuel_by_code("LO").product == "lube"
    other.close()
