from datetime import datetime

import pytest

from bunkercalc.core.models import Reading
from bunkercalc.core.trends import build_trend, grade_points
from bunkercalc.data.db import Database

GRADES = {1: "HFO", 2: "HFO", 3: "MDO"}


def readings(*rows):
    """Rows of (tank id, "day hh:mm" in December 2026, mass[, grade])."""
    found = []
    for number, (tank, when, mass, *grade) in enumerate(rows, start=1):
        day, clock = when.split()
        found.append(
            Reading(number, tank, f"2026-12-{int(day):02d}T{clock}:00", None, 0, 15,
                    0.95, mass, 1.0, mass, fuel_code=grade[0] if grade else "HFO")
        )
    return found


def trend(*rows, grade="HFO", since=None):
    return build_trend(grade_points(readings(*rows), GRADES).get(grade, []), since)


def test_consumption_and_rate():
    got = trend((1, "1 08:00", 100), (2, "1 08:10", 50), (1, "3 08:00", 80), (2, "3 08:10", 50))
    assert [point.mass for point in got.points] == [150, 130]
    assert all(point.complete for point in got.points)
    assert (got.consumed, got.received) == (20, 0)
    assert got.rate == pytest.approx(10)
    assert [(flow.tank_id, flow.decrease) for flow in got.flows] == [(1, 20), (2, 0)]


def test_transfer_is_not_consumption():
    got = trend((1, "1 08:00", 100), (2, "1 08:10", 10), (1, "2 08:00", 70), (2, "2 08:10", 35))
    assert got.consumed == pytest.approx(5)
    flows = {flow.tank_id: (flow.decrease, flow.increase) for flow in got.flows}
    assert flows == {1: (30, 0), 2: (0, 25)}


def test_bunkering_is_received_and_kept_out_of_the_average():
    got = trend((1, "1 08:00", 50), (1, "2 08:00", 40), (1, "3 08:00", 240), (1, "4 08:00", 220))
    assert (got.consumed, got.received) == (30, 200)
    assert [interval.rate for interval in got.intervals] == [10, None, 20]
    assert got.rate == pytest.approx(15)


def test_missed_tank_keeps_its_value_and_marks_the_round():
    got = trend(
        (1, "1 08:00", 100), (2, "1 08:10", 50),
        (1, "2 08:00", 90),
        (1, "3 08:00", 80), (2, "3 08:10", 45),
    )
    assert [point.mass for point in got.points] == [150, 140, 125]
    assert [point.complete for point in got.points] == [True, False, True]
    assert [interval.complete for interval in got.intervals] == [False, False]
    assert got.consumed == 25


def test_first_reading_of_a_tank_is_not_received():
    got = trend((1, "1 08:00", 100), (1, "2 08:00", 90), (2, "2 08:10", 60))
    assert [point.mass for point in got.points] == [100, 150]
    assert (got.consumed, got.received) == (10, 0)


def test_tank_that_changed_its_grade_starts_anew():
    rows = [
        (1, "1 08:00", 100), (2, "1 08:10", 50),
        (1, "2 08:00", 95), (2, "2 08:10", 30, "MDO"),
        (1, "3 08:00", 90), (2, "3 08:10", 20, "MDO"),
    ]
    heavy, diesel = trend(*rows), trend(*rows, grade="MDO")
    assert [point.mass for point in heavy.points] == [150, 95, 90]
    assert (heavy.consumed, heavy.received) == (10, 0)
    assert (diesel.consumed, diesel.received) == (10, 0)


def test_last_reading_of_a_round_counts():
    got = trend((1, "1 08:00", 100), (1, "1 08:30", 98), (1, "2 08:00", 90))
    assert [point.mass for point in got.points] == [98, 90]


def test_frequent_readings_do_not_grow_into_one_round():
    got = trend(*((1, f"1 {hour:02d}:00", 100 - hour) for hour in range(8)))
    assert len(got.points) == 4
    assert all(interval.rate == pytest.approx(24) for interval in got.intervals)


def test_order_of_input_does_not_matter():
    rows = readings((1, "1 08:00", 100), (1, "2 08:00", 90), (1, "3 08:00", 70))
    assert grade_points(rows, GRADES) == grade_points(rows[::-1], GRADES)


def test_period_starts_from_the_reading_before_it():
    rows = [(1, "1 08:00", 100), (1, "5 08:00", 80), (1, "9 08:00", 50)]
    got = trend(*rows, since=datetime(2026, 12, 7))
    assert [point.mass for point in got.points] == [80, 50]
    assert got.consumed == 30
    assert trend(*rows, since=datetime(2026, 12, 20)).points == ()


def test_nothing_or_one_round():
    assert trend().points == () and trend().rate is None
    one = trend((1, "1 08:00", 100))
    assert len(one.points) == 1 and one.intervals == () and one.rate is None


def test_unusable_time_and_missing_grade():
    good = readings((3, "1 08:00", 5, None))
    broken = Reading(9, 1, "yesterday", None, 0, 15, 0.95, 1, 1, 1, fuel_code="HFO")
    assert list(grade_points([*good, broken], GRADES)) == ["MDO"]


def test_readings_of_a_vessel():
    db = Database()
    fuel = db.fuel_by_code("HFO").id
    ship, other = db.add_vessel("One"), db.add_vessel("Two")
    tank, foreign = db.add_tank(ship, "1P", fuel), db.add_tank(other, "1P", fuel)
    for day in (3, 1, 2):
        db.add_reading(tank, 1, 0, 15, 0.95, day, 1, day, taken_at=f"2026-12-0{day}T08:00:00")
    db.add_reading(foreign, 1, 0, 15, 0.95, 9, 1, 9)
    assert [reading.mass for reading in db.vessel_readings(ship)] == [1, 2, 3]
