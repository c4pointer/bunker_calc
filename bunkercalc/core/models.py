"""Plain data objects shared by the storage and UI layers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

MODE_TABLE = "table"  # level is looked up in a sounding table
MODE_DIRECT = "direct"  # the gauge reading already is a volume in m3
MODES = (MODE_TABLE, MODE_DIRECT)

LEVEL_SOUNDING = "sounding"
LEVEL_ULLAGE = "ullage"
LEVEL_KINDS = (LEVEL_SOUNDING, LEVEL_ULLAGE)


@dataclass(frozen=True)
class Fuel:
    id: int
    code: str
    name: str
    density: float  # default density at 15 degC, kg/l
    color: str  # "#RRGGBB"
    position: int = 0
    product: str = "fuel"  # "fuel" or "lube", selects the correction table


@dataclass(frozen=True)
class Vessel:
    id: int
    name: str
    trim: float = 0.0  # last used trim, metres


@dataclass(frozen=True)
class Tank:
    id: int
    vessel_id: int
    name: str
    fuel_id: int
    mode: str
    level_kind: str
    density: float  # density at 15 degC used for the next calculation, kg/l
    capacity: Optional[float]  # m3, optional for direct tanks
    position: int = 0
    height: Optional[float] = None  # reference height, cm; None = table maximum
    input_kind: Optional[str] = None  # how the level was last entered


@dataclass(frozen=True)
class Reading:
    id: int
    tank_id: int
    taken_at: str  # ISO 8601 local time
    level: Optional[float]  # cm for table tanks, None for direct tanks
    trim: float
    temperature: float
    density: float
    volume: float  # observed volume, m3
    vcf: float
    mass: float  # metric tons in air
    # What was read from the tape when it was not the level of the table:
    # the ullage for a sounding table and the other way round.
    measured: Optional[float] = None  # cm
    measured_kind: Optional[str] = None
    # How things were when the reading was taken; the tank may change later.
    level_kind: Optional[str] = None
    fuel_code: Optional[str] = None
    trim_entered: Optional[float] = None  # for tanks with trim columns

    @property
    def levels(self) -> dict[str, float]:
        """Known levels in cm by kind, "sounding" and "ullage"."""
        found = {}
        if self.level is not None and self.level_kind:
            found[self.level_kind] = self.level
        if self.measured is not None and self.measured_kind:
            found[self.measured_kind] = self.measured
        return found

    @property
    def trim_clamped(self) -> bool:
        """Whether the entered trim was outside the table."""
        return self.trim_entered is not None and abs(self.trim_entered - self.trim) > 1e-9


@dataclass(frozen=True)
class TankStatus:
    """A tank together with what the list screen needs to show."""

    tank: Tank
    fuel: Fuel
    capacity: Optional[float]
    reading: Optional[Reading]

    @property
    def fill_ratio(self) -> Optional[float]:
        if not self.reading or not self.capacity:
            return None
        return max(0.0, min(1.0, self.reading.volume / self.capacity))


@dataclass(frozen=True)
class FuelTotal:
    fuel: Fuel
    volume: float
    mass: float
    tanks_total: int
    tanks_measured: int
