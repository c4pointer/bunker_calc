"""Fuel on board over time and consumption, worked out from stored readings.

Tanks are sounded one after another, so readings are first put together into
rounds. Between two rounds the net change of all tanks of a grade counts: a
transfer between them cancels out, a decrease is consumption and an increase
is fuel received.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Mapping, Optional, Sequence

from .models import Reading

ROUND_LENGTH = timedelta(hours=2)  # from the first reading of a round
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Point:
    """What was known about one grade after a sounding round."""

    time: datetime  # start of the round, so points are never minutes apart
    mass: float  # MT, all tanks of the grade measured so far
    masses: Mapping[int, float]  # last known mass by tank id
    changes: Mapping[int, float]  # since the previous reading, by tank id
    measured: frozenset[int]  # tanks measured in this round

    @property
    def complete(self) -> bool:
        """Whether every known tank of the grade was measured in the round."""
        return self.measured >= self.masses.keys()


@dataclass(frozen=True)
class Interval:
    """The time between two neighbouring rounds."""

    start: datetime
    end: datetime
    change: float  # MT, net of transfers; negative when fuel was used
    complete: bool

    @property
    def consumed(self) -> float:
        return max(0.0, -self.change)

    @property
    def received(self) -> float:
        return max(0.0, self.change)

    @property
    def rate(self) -> Optional[float]:
        """Consumption in MT per day; unknown when fuel was received."""
        if self.change > 0:
            return None
        return self.consumed / ((self.end - self.start) / DAY)


@dataclass(frozen=True)
class TankFlow:
    tank_id: int
    decrease: float  # MT, sum of all drops
    increase: float


@dataclass(frozen=True)
class Trend:
    points: tuple[Point, ...] = ()
    intervals: tuple[Interval, ...] = ()
    flows: tuple[TankFlow, ...] = ()  # the largest decrease first

    @property
    def consumed(self) -> float:
        return sum(interval.consumed for interval in self.intervals)

    @property
    def received(self) -> float:
        return sum(interval.received for interval in self.intervals)

    @property
    def rate(self) -> Optional[float]:
        """Average MT per day over the intervals without bunkering."""
        known = [item for item in self.intervals if item.rate is not None]
        if not known:
            return None
        time = sum((item.end - item.start for item in known), timedelta())
        return sum(item.consumed for item in known) / (time / DAY)


def _time(reading: Reading) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(reading.taken_at).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _rounds(readings: Iterable[Reading]) -> list[list[tuple[datetime, Reading]]]:
    timed = [(time, item) for item in readings if (time := _time(item)) is not None]
    timed.sort(key=lambda pair: (pair[0], pair[1].id))
    rounds: list[list[tuple[datetime, Reading]]] = []
    for time, reading in timed:
        if rounds and time - rounds[-1][0][0] < ROUND_LENGTH:
            rounds[-1].append((time, reading))
        else:
            rounds.append([(time, reading)])
    return rounds


def grade_points(
    readings: Iterable[Reading], tank_grades: Mapping[int, str]
) -> dict[str, list[Point]]:
    """The points of every fuel grade, oldest first.

    ``tank_grades`` gives the present grade of each tank, used for readings
    that do not say what was measured.
    """
    known: dict[int, tuple[str, float]] = {}  # tank id: grade and mass
    found: dict[str, list[Point]] = {}
    for sounded in _rounds(readings):
        latest = {reading.tank_id: reading for _, reading in sounded}
        changes: dict[int, float] = {}
        touched = set()
        for tank_id, reading in latest.items():
            grade = reading.fuel_code or tank_grades.get(tank_id, "")
            before = known.get(tank_id)
            if before is not None:
                touched.add(before[0])  # the tank may have left that grade
                if before[0] == grade:
                    changes[tank_id] = reading.mass - before[1]
            touched.add(grade)
            known[tank_id] = (grade, reading.mass)
        for grade in touched:
            masses = {tank: mass for tank, (code, mass) in known.items() if code == grade}
            if not masses:
                continue
            measured = frozenset(masses.keys() & latest.keys())
            found.setdefault(grade, []).append(
                Point(
                    time=sounded[0][0],
                    mass=sum(masses.values()),
                    masses=masses,
                    changes={tank: changes[tank] for tank in measured & changes.keys()},
                    measured=measured,
                )
            )
    return found


def build_trend(points: Sequence[Point], since: Optional[datetime] = None) -> Trend:
    """Summary of the points from ``since`` on.

    The last point before ``since`` is included as the starting value; without
    it the first consumption of the period would be lost.
    """
    first = 0
    if since is not None:
        first = next((i for i, item in enumerate(points) if item.time >= since), len(points))
        if first == len(points):
            return Trend()
        first = max(0, first - 1)
    points = points[first:]
    intervals = []
    flows: dict[int, list[float]] = {}
    for before, after in zip(points, points[1:]):
        intervals.append(
            Interval(
                start=before.time,
                end=after.time,
                change=sum(after.changes.values()),
                complete=before.complete and after.complete,
            )
        )
        for tank_id, change in after.changes.items():
            flow = flows.setdefault(tank_id, [0.0, 0.0])
            flow[change > 0] += abs(change)
    return Trend(
        points=tuple(points),
        intervals=tuple(intervals),
        flows=tuple(
            sorted(
                (TankFlow(tank, *flow) for tank, flow in flows.items()),
                key=lambda flow: (-flow.decrease, -flow.increase, flow.tank_id),
            )
        ),
    )
