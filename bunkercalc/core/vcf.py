"""Volume correction and mass calculation for petroleum products.

Implements the generalized products equation of ASTM D1250-80 / API MPMS 11.1
Table 54B (volume correction to 15 degC for a known density at 15 degC):

    alpha = K0 / rho15**2 + K1 / rho15          (thermal expansion coefficient)
    VCF   = exp(-alpha * dT * (1 + 0.8 * alpha * dT)),  dT = t - 15

Mass in air (metric tons) follows the usual bunker survey practice:

    MT = V_observed * VCF * (rho15 - 0.0011)

where 0.0011 t/m3 converts density in vacuum to density in air (Table 56).

Lubricating oils expand differently and use Table 54D, where alpha is simply
0.6278 / rho15.

The module is pure Python on purpose: it must be importable and testable
without Kivy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

PRODUCT_FUEL = "fuel"
PRODUCT_LUBE = "lube"
PRODUCTS = (PRODUCT_FUEL, PRODUCT_LUBE)
# Name of the correction table for each product group.
TABLES = {PRODUCT_FUEL: "54B", PRODUCT_LUBE: "54D"}

STANDARD_TEMP_C = 15.0
# Density-in-vacuum to density-in-air correction, t/m3 (ASTM Table 56).
AIR_BUOYANCY_T_M3 = 0.0011

# Density range covered by Table 54B, kg/m3 at 15 degC.
MIN_DENSITY_KG_M3 = 653.0
MAX_DENSITY_KG_M3 = 1075.0
# Table 54D, lubricating oils.
MIN_LUBE_KG_M3 = 800.0
MAX_LUBE_KG_M3 = 1164.0
LUBE_K1 = 0.6278

# Observed temperature range accepted by the calculator, degC.
MIN_TEMP_C = -20.0
MAX_TEMP_C = 150.0

# Densities below this value are assumed to be given in kg/l (t/m3).
_KG_PER_LITRE_LIMIT = 2.0


class CalculationError(ValueError):
    """Raised when an input value is outside the supported range."""


@dataclass(frozen=True)
class MassResult:
    """Outcome of a single tank calculation."""

    volume_observed_m3: float
    temperature_c: float
    density15_kg_m3: float
    vcf: float
    volume15_m3: float
    wcf: float
    mass_mt: float


def density_range(product: str = PRODUCT_FUEL) -> tuple[float, float]:
    """Densities at 15 degC covered by the table of a product group, kg/m3."""
    if product == PRODUCT_LUBE:
        return MIN_LUBE_KG_M3, MAX_LUBE_KG_M3
    return MIN_DENSITY_KG_M3, MAX_DENSITY_KG_M3


def normalize_density(density: float, product: str = PRODUCT_FUEL) -> float:
    """Return density at 15 degC in kg/m3.

    Accepts either kg/l (for example ``0.9588``) or kg/m3 (``958.8``).
    """
    try:
        value = float(density)
    except (TypeError, ValueError) as exc:
        raise CalculationError("Density is not a number") from exc
    if not math.isfinite(value) or value <= 0:
        raise CalculationError("Density must be positive")
    if value < _KG_PER_LITRE_LIMIT:
        value *= 1000.0
    lowest, highest = density_range(product)
    if not lowest <= value <= highest:
        raise CalculationError(
            f"Density {value:.1f} kg/m3 is outside {lowest:.0f}-{highest:.0f} kg/m3"
        )
    return value


def thermal_expansion_coefficient(
    density15_kg_m3: float, product: str = PRODUCT_FUEL
) -> float:
    """Thermal expansion coefficient at 15 degC (1/degC), Table 54B or 54D."""
    rho = normalize_density(density15_kg_m3, product)
    if product == PRODUCT_LUBE:
        return round(LUBE_K1 / rho, 7)
    if rho <= 770.5:  # gasolines
        alpha = 346.4228 / rho**2 + 0.4388 / rho
    elif rho <= 787.5:  # transition zone
        alpha = 2680.3206 / rho**2 - 0.00336312
    elif rho <= 838.5:  # jet fuels and kerosenes
        alpha = 594.5418 / rho**2
    else:  # diesel, gas oils and fuel oils
        alpha = 186.9696 / rho**2 + 0.4862 / rho
    return round(alpha, 7)


def volume_correction_factor(
    density15_kg_m3: float, temperature_c: float, product: str = PRODUCT_FUEL
) -> float:
    """VCF from the observed temperature to 15 degC, rounded to 4 decimals."""
    try:
        temp = float(temperature_c)
    except (TypeError, ValueError) as exc:
        raise CalculationError("Temperature is not a number") from exc
    if not math.isfinite(temp) or not MIN_TEMP_C <= temp <= MAX_TEMP_C:
        raise CalculationError(
            f"Temperature must be within {MIN_TEMP_C:.0f}..{MAX_TEMP_C:.0f} degC"
        )
    alpha = thermal_expansion_coefficient(density15_kg_m3, product)
    delta = temp - STANDARD_TEMP_C
    return round(math.exp(-alpha * delta * (1 + 0.8 * alpha * delta)), 4)


def weight_correction_factor(
    density15_kg_m3: float, product: str = PRODUCT_FUEL
) -> float:
    """Density in air, t/m3."""
    return normalize_density(density15_kg_m3, product) / 1000.0 - AIR_BUOYANCY_T_M3


def calculate_mass(
    volume_observed_m3: float,
    density15: float,
    temperature_c: float,
    product: str = PRODUCT_FUEL,
) -> MassResult:
    """Convert an observed volume into standard volume and metric tons in air."""
    try:
        volume = float(volume_observed_m3)
    except (TypeError, ValueError) as exc:
        raise CalculationError("Volume is not a number") from exc
    if not math.isfinite(volume) or volume < 0:
        raise CalculationError("Volume must not be negative")
    rho = normalize_density(density15, product)
    vcf = volume_correction_factor(rho, temperature_c, product)
    wcf = weight_correction_factor(rho, product)
    volume15 = volume * vcf
    return MassResult(
        volume_observed_m3=volume,
        temperature_c=float(temperature_c),
        density15_kg_m3=rho,
        vcf=vcf,
        volume15_m3=volume15,
        wcf=wcf,
        mass_mt=volume15 * wcf,
    )
