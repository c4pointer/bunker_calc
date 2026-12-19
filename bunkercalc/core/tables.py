"""Sounding (calibration) table lookup with interpolation.

A table maps a tank level to a volume. Real calibration tables often carry
several volume columns, one per trim value, so the table is stored as a set of
curves keyed by trim. Lookups interpolate linearly along the level and then
linearly between the two neighbouring trim curves.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence


class TableError(ValueError):
    """Raised when a table is malformed or a level is outside of it."""


@dataclass(frozen=True)
class Curve:
    """Level -> volume curve for one trim value. Levels ascend strictly."""

    levels: tuple[float, ...]
    volumes: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.levels) != len(self.volumes):
            raise TableError("Levels and volumes differ in length")
        if not self.levels:
            raise TableError("Curve has no rows")
        if any(b <= a for a, b in zip(self.levels, self.levels[1:])):
            raise TableError("Levels must ascend without duplicates")

    @property
    def min_level(self) -> float:
        return self.levels[0]

    @property
    def max_level(self) -> float:
        return self.levels[-1]

    def volume(self, level: float) -> float:
        if level < self.min_level or level > self.max_level:
            raise TableError(
                f"Level {level:g} is outside the table "
                f"({self.min_level:g}..{self.max_level:g})"
            )
        idx = bisect_left(self.levels, level)
        if self.levels[idx] == level:
            return self.volumes[idx]
        lo_level, hi_level = self.levels[idx - 1], self.levels[idx]
        lo_vol, hi_vol = self.volumes[idx - 1], self.volumes[idx]
        share = (level - lo_level) / (hi_level - lo_level)
        return lo_vol + (hi_vol - lo_vol) * share


def volumes_by_trim(
    rows: Iterable[Sequence[float]],
) -> dict[float, list[float]]:
    """Volumes of ``(trim, level, volume)`` rows in the order of the levels."""
    grouped: dict[float, list[float]] = {}
    for trim, _, volume in sorted(rows):
        grouped.setdefault(trim, []).append(volume)
    return grouped


def direction_changes(volumes: Sequence[float]) -> int:
    """How many steps go against the main direction of a curve."""
    steps = list(zip(volumes, volumes[1:]))
    rising = sum(b >= a for a, b in steps)
    falling = sum(b <= a for a, b in steps)
    return min(len(steps) - rising, len(steps) - falling)


@dataclass(frozen=True)
class Lookup:
    """Result of a table lookup."""

    volume: float
    trim_used: float
    trim_clamped: bool


class SoundingTable:
    """Calibration table of one tank."""

    def __init__(self, curves: Mapping[float, Curve]):
        if not curves:
            raise TableError("Table has no data")
        self._trims: tuple[float, ...] = tuple(sorted(curves))
        self._curves = {trim: curves[trim] for trim in self._trims}

    @classmethod
    def from_rows(cls, rows: Iterable[Sequence[float]]) -> "SoundingTable":
        """Build a table from ``(trim, level, volume)`` rows in any order."""
        grouped: dict[float, dict[float, float]] = {}
        for trim, level, volume in rows:
            grouped.setdefault(float(trim), {})[float(level)] = float(volume)
        curves = {}
        for trim, points in grouped.items():
            levels = tuple(sorted(points))
            curves[trim] = Curve(levels, tuple(points[lv] for lv in levels))
        return cls(curves)

    @classmethod
    def from_columns(
        cls, levels: Sequence[float], volumes: Sequence[float], trim: float = 0.0
    ) -> "SoundingTable":
        return cls.from_rows((trim, lv, vol) for lv, vol in zip(levels, volumes))

    @property
    def trims(self) -> tuple[float, ...]:
        return self._trims

    @property
    def has_trim(self) -> bool:
        return len(self._trims) > 1

    def curve(self, trim: float) -> Curve:
        return self._curves[trim]

    @property
    def min_level(self) -> float:
        return max(curve.min_level for curve in self._curves.values())

    @property
    def max_level(self) -> float:
        return min(curve.max_level for curve in self._curves.values())

    @property
    def capacity(self) -> float:
        """Largest volume found in the table."""
        return max(max(curve.volumes) for curve in self._curves.values())

    @property
    def row_count(self) -> int:
        return sum(len(curve.levels) for curve in self._curves.values())

    def rows(self) -> list[tuple[float, float, float]]:
        """All rows as ``(trim, level, volume)`` sorted by trim and level."""
        return [
            (trim, level, volume)
            for trim in self._trims
            for level, volume in zip(
                self._curves[trim].levels, self._curves[trim].volumes
            )
        ]

    def lookup(self, level: float, trim: float = 0.0) -> Lookup:
        """Volume for a level, interpolated between rows and trim curves.

        A trim outside the tabulated range is clamped to the nearest curve and
        reported through ``trim_clamped``; a level outside the table raises.
        """
        level = float(level)
        trim = float(trim)
        trims = self._trims
        if len(trims) == 1:
            only = trims[0]
            return Lookup(self._curves[only].volume(level), only, False)
        if trim <= trims[0]:
            return Lookup(
                self._curves[trims[0]].volume(level), trims[0], trim < trims[0]
            )
        if trim >= trims[-1]:
            return Lookup(
                self._curves[trims[-1]].volume(level), trims[-1], trim > trims[-1]
            )
        idx = bisect_left(trims, trim)
        if trims[idx] == trim:
            return Lookup(self._curves[trim].volume(level), trim, False)
        lo_trim, hi_trim = trims[idx - 1], trims[idx]
        lo_vol = self._curves[lo_trim].volume(level)
        hi_vol = self._curves[hi_trim].volume(level)
        share = (trim - lo_trim) / (hi_trim - lo_trim)
        return Lookup(lo_vol + (hi_vol - lo_vol) * share, trim, False)
