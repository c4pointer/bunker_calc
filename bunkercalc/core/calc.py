"""Turn a gauge reading of one tank into volume and mass."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from .models import MODE_DIRECT
from .tables import SoundingTable, TableError
from .vcf import PRODUCT_FUEL, CalculationError, MassResult, calculate_mass


@dataclass(frozen=True)
class Measurement:
    level: Optional[float]
    trim: float
    trim_clamped: bool
    result: MassResult

    @property
    def volume(self) -> float:
        return self.result.volume_observed_m3

    @property
    def mass(self) -> float:
        return self.result.mass_mt


def opposite_level(value: float, height: float) -> float:
    """Convert ullage into sounding or back for a reference height, all in cm.

    The tape goes down from the reference point until it touches the fuel, so
    ``sounding = height - ullage``, for example 150 - 40 = 110.
    """
    if not math.isfinite(value) or value < 0:
        raise CalculationError("Level must not be negative")
    if value > height:
        raise CalculationError(f"Level {value:g} cm exceeds the height {height:g} cm")
    return round(height - value, 6)


def measure(
    mode: str,
    table: Optional[SoundingTable],
    reading: float,
    temperature: float,
    density: float,
    trim: float = 0.0,
    capacity: Optional[float] = None,
    product: str = PRODUCT_FUEL,
) -> Measurement:
    """Calculate a tank.

    ``reading`` is the sounding/ullage in cm for table tanks and the volume in
    m3 for direct tanks. Raises ``CalculationError`` with a message that can be
    shown to the user.
    """
    try:
        value = float(reading)
    except (TypeError, ValueError) as exc:
        raise CalculationError("Reading is not a number") from exc
    if not math.isfinite(value):
        raise CalculationError("Reading is not a number")

    if mode == MODE_DIRECT:
        if value < 0:
            raise CalculationError("Volume must not be negative")
        if capacity and value > capacity:
            raise CalculationError(f"Volume exceeds tank capacity {capacity:g} m3")
        return Measurement(None, 0.0, False, calculate_mass(value, density, temperature, product))

    if table is None:
        raise CalculationError("Tank has no sounding table yet")
    try:
        found = table.lookup(value, trim)
    except TableError as exc:
        raise CalculationError(str(exc)) from exc
    return Measurement(
        value,
        found.trim_used,
        found.trim_clamped,
        calculate_mass(found.volume, density, temperature, product),
    )
