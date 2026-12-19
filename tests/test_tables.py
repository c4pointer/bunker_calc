import pytest

from bunkercalc.core.calc import measure
from bunkercalc.core.models import MODE_DIRECT, MODE_TABLE
from bunkercalc.core.tables import Curve, SoundingTable, TableError
from bunkercalc.core.vcf import CalculationError


@pytest.fixture
def table():
    return SoundingTable.from_columns([0, 10, 20, 40], [1.0, 3.0, 7.0, 20.0])


def test_exact_row(table):
    assert table.lookup(10).volume == 3.0


def test_interpolates_between_rows(table):
    assert table.lookup(15).volume == pytest.approx(5.0)
    assert table.lookup(25).volume == pytest.approx(7.0 + 13.0 * 0.25)
    assert table.lookup(0.5).volume == pytest.approx(1.1)


def test_bounds(table):
    assert table.min_level == 0
    assert table.max_level == 40
    assert table.capacity == 20.0
    assert table.lookup(0).volume == 1.0
    assert table.lookup(40).volume == 20.0


@pytest.mark.parametrize("level", [-0.1, 40.1, 1000])
def test_level_outside_table_raises(table, level):
    with pytest.raises(TableError):
        table.lookup(level)


def test_rows_may_arrive_unsorted():
    table = SoundingTable.from_rows([(0, 20, 7.0), (0, 0, 1.0), (0, 10, 3.0)])
    assert table.curve(0.0).levels == (0.0, 10.0, 20.0)


def test_duplicate_levels_rejected():
    with pytest.raises(TableError):
        Curve((0.0, 0.0), (1.0, 2.0))


def test_empty_table_rejected():
    with pytest.raises(TableError):
        SoundingTable({})


@pytest.fixture
def trim_table():
    return SoundingTable.from_rows(
        [
            (-1.0, 0, 0.0), (-1.0, 100, 80.0),
            (0.0, 0, 0.0), (0.0, 100, 100.0),
            (2.0, 0, 0.0), (2.0, 100, 140.0),
        ]
    )


def test_trim_interpolation(trim_table):
    assert trim_table.has_trim
    assert trim_table.trims == (-1.0, 0.0, 2.0)
    assert trim_table.lookup(50, 0.0).volume == pytest.approx(50.0)
    assert trim_table.lookup(50, -0.5).volume == pytest.approx(45.0)
    assert trim_table.lookup(50, 1.0).volume == pytest.approx(60.0)
    assert trim_table.lookup(100, 2.0).volume == pytest.approx(140.0)


def test_trim_outside_table_is_clamped(trim_table):
    found = trim_table.lookup(50, 5.0)
    assert found.volume == pytest.approx(70.0)
    assert found.trim_used == 2.0
    assert found.trim_clamped
    assert trim_table.lookup(50, -3.0).trim_clamped
    assert not trim_table.lookup(50, 2.0).trim_clamped


def test_single_curve_ignores_trim(table):
    found = table.lookup(10, trim=1.5)
    assert found.volume == 3.0
    assert not found.trim_clamped


def test_ullage_table_decreases():
    table = SoundingTable.from_columns([0, 100], [50.0, 0.0])
    assert table.lookup(25).volume == pytest.approx(37.5)
    assert table.capacity == 50.0


def test_measure_table_tank(table):
    measurement = measure(MODE_TABLE, table, 15, 15, 0.95)
    assert measurement.volume == pytest.approx(5.0)
    assert measurement.mass == pytest.approx(5.0 * (0.95 - 0.0011))
    assert measurement.level == 15


def test_measure_direct_tank():
    measurement = measure(MODE_DIRECT, None, 31.5, 15, 0.9455)
    assert measurement.volume == 31.5
    assert measurement.level is None


def test_measure_direct_respects_capacity():
    with pytest.raises(CalculationError):
        measure(MODE_DIRECT, None, 80, 15, 0.9455, capacity=60)


@pytest.mark.parametrize("reading", ["", "abc", None, float("nan")])
def test_measure_rejects_garbage(table, reading):
    with pytest.raises(CalculationError):
        measure(MODE_TABLE, table, reading, 15, 0.95)


def test_measure_without_table():
    with pytest.raises(CalculationError):
        measure(MODE_TABLE, None, 10, 15, 0.95)


def test_measure_reports_level_out_of_range(table):
    with pytest.raises(CalculationError, match="outside the table"):
        measure(MODE_TABLE, table, 41, 15, 0.95)
