import math

import pytest

from bunkercalc.core import vcf
from tests import legacy_vol_correction as legacy


def test_fuel_oil_alpha():
    # K0 = 186.9696, K1 = 0.4862 for fuel oils.
    assert vcf.thermal_expansion_coefficient(950.0) == round(
        186.9696 / 950.0**2 + 0.4862 / 950.0, 7
    )


@pytest.mark.parametrize(
    "density, expected",
    [
        (700.0, 346.4228 / 700.0**2 + 0.4388 / 700.0),
        (780.0, 2680.3206 / 780.0**2 - 0.00336312),
        (820.0, 594.5418 / 820.0**2),
        (860.0, 186.9696 / 860.0**2 + 0.4862 / 860.0),
    ],
)
def test_alpha_by_product_group(density, expected):
    assert vcf.thermal_expansion_coefficient(density) == pytest.approx(expected, abs=1e-7)


def test_vcf_is_one_at_standard_temperature():
    assert vcf.volume_correction_factor(950.0, 15.0) == 1.0


def _reference_vcf(density, temp):
    """The Table 54B equation written out independently of the module."""
    alpha = 186.9696 / density**2 + 0.4862 / density
    delta = temp - 15.0
    return math.exp(-alpha * delta * (1 + 0.8 * alpha * delta))


@pytest.mark.parametrize(
    "density, temp, expected",
    [(950.0, 50.0, 0.9747), (860.0, 30.0, 0.9877), (990.0, 90.0, 0.9482)],
)
def test_vcf_fuel_oil_values(density, temp, expected):
    assert vcf.volume_correction_factor(density, temp) == expected
    assert _reference_vcf(density, temp) == pytest.approx(expected, abs=5e-5)


def test_vcf_above_one_for_cold_fuel():
    cold = vcf.volume_correction_factor(860.0, 10.0)
    assert cold > 1.0
    # Symmetric to first order around 15 degC.
    warm = vcf.volume_correction_factor(860.0, 20.0)
    assert cold - 1.0 == pytest.approx(1.0 - warm, abs=2e-4)


def test_density_accepts_both_units():
    assert vcf.normalize_density(0.9588) == pytest.approx(958.8)
    assert vcf.normalize_density(958.8) == 958.8


@pytest.mark.parametrize("density", [0, -1, 0.5, 1.2, 500, 1200, "abc", None, math.nan])
def test_density_out_of_range(density):
    with pytest.raises(vcf.CalculationError):
        vcf.normalize_density(density)


@pytest.mark.parametrize("temp", [-50, 200, "x", math.inf])
def test_temperature_out_of_range(temp):
    with pytest.raises(vcf.CalculationError):
        vcf.volume_correction_factor(950.0, temp)


def test_mass_calculation():
    result = vcf.calculate_mass(100.0, 0.9500, 50.0)
    assert result.vcf == 0.9747
    assert result.wcf == pytest.approx(0.9489)
    assert result.volume15_m3 == pytest.approx(97.47)
    assert result.mass_mt == pytest.approx(97.47 * 0.9489)


def test_negative_volume_rejected():
    with pytest.raises(vcf.CalculationError):
        vcf.calculate_mass(-1.0, 0.95, 15)


@pytest.mark.parametrize("density", [0.8500, 0.8655, 0.9455, 0.9482, 0.9507, 0.9855, 1.0100])
@pytest.mark.parametrize("temp", [15, 16, 25, 40, 50, 65, 90, 120])
@pytest.mark.parametrize("volume", [0.77, 42.69, 152.96, 403.65])
def test_matches_version_1_at_and_above_15_degrees(density, temp, volume):
    """Version 1.x was correct for whole temperatures from 15 degC upwards."""
    old = legacy.vol_correction_factor_calc(density * 1000, volume, temp)
    new = vcf.calculate_mass(volume, density, temp)
    assert f"{round(new.mass_mt, 2)}" == old


def test_version_1_truncated_temperatures_below_15_degrees():
    """Documents the 1.x defect: 10 degC was calculated as if it were 11 degC."""
    old = float(legacy.vol_correction_factor_calc(860.0, 100.0, 10))
    as_eleven = vcf.calculate_mass(100.0, 0.86, 11).mass_mt
    correct = vcf.calculate_mass(100.0, 0.86, 10).mass_mt
    assert old == pytest.approx(as_eleven, abs=0.006)
    assert correct > old


def test_lubricating_oils_use_table_54d():
    """alpha = 0.6278 / rho for lubricating oils."""
    assert vcf.thermal_expansion_coefficient(900, "lube") == round(0.6278 / 900, 7)
    delta, alpha = 45.0, 0.6278 / 900
    expected = math.exp(-alpha * delta * (1 + 0.8 * alpha * delta))
    oil = vcf.volume_correction_factor(900, 60, "lube")
    assert oil == pytest.approx(expected, abs=5e-5)
    assert oil > vcf.volume_correction_factor(900, 60, "fuel")  # expands less
    assert vcf.volume_correction_factor(900, 15, "lube") == 1.0


def test_density_range_depends_on_the_product():
    assert vcf.normalize_density(1.10, "lube") == pytest.approx(1100)
    for density, product in ((1.10, "fuel"), (0.75, "lube"), (1.2, "lube")):
        with pytest.raises(vcf.CalculationError):
            vcf.normalize_density(density, product)
