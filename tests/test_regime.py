"""Tests for regime classification logic — imported from core.py.

No more copied functions or thresholds. Tests import directly from the
single source of truth.
"""

import pytest
from dashboard.core import classify_regime
from dashboard.config import (
    GROWTH_HIGH,
    GROWTH_LOW,
    INFLATION_HIGH,
    INFLATION_LOW,
)


# ----- Test each regime -----


def test_goldilocks():
    """High real growth (>2.5%) + low inflation (<2.5%) → Goldilocks."""
    row = {"GDPC1": 0.035, "CPIAUCNS": 0.02}
    assert classify_regime(row) == "Goldilocks"


def test_overheating_high_growth():
    """High real growth + high inflation → Overheating."""
    row = {"GDPC1": 0.035, "CPIAUCNS": 0.04}
    assert classify_regime(row) == "Overheating"


def test_overheating_moderate_growth():
    """Moderate real growth (1.0-2.5%) + moderate inflation (>=2.5%) → Overheating."""
    row = {"GDPC1": 0.018, "CPIAUCNS": 0.026}
    assert classify_regime(row) == "Overheating"


def test_stagflation():
    """Low real growth (<=1.0%) + high inflation (>=3.0%) → Stagflation."""
    row = {"GDPC1": 0.005, "CPIAUCNS": 0.04}
    assert classify_regime(row) == "Stagflation"


def test_reflation():
    """Moderate real growth (1.0-2.5%) + low inflation (<2.5%) → Reflation."""
    row = {"GDPC1": 0.018, "CPIAUCNS": 0.02}
    assert classify_regime(row) == "Reflation"


def test_deflation():
    """Low real growth (<=1.0%) + low inflation (<3.0%) → Deflation."""
    row = {"GDPC1": 0.005, "CPIAUCNS": 0.02}
    assert classify_regime(row) == "Deflation"


# ----- Edge cases -----


def test_boundary_goldilocks_growth():
    """Real GDP exactly at GROWTH_HIGH should NOT be Goldilocks (requires >)."""
    row = {"GDPC1": GROWTH_HIGH, "CPIAUCNS": 0.02}
    assert classify_regime(row) != "Goldilocks"


def test_boundary_stagflation_inflation():
    """CPI exactly at INFLATION_HIGH with weak real growth → Stagflation."""
    row = {"GDPC1": 0.005, "CPIAUCNS": INFLATION_HIGH}
    assert classify_regime(row) == "Stagflation"


def test_missing_keys_defaults_to_zero():
    """Missing GDPC1/CPI keys should default to 0 → Deflation."""
    row = {}
    assert classify_regime(row) == "Deflation"


def test_legacy_nominal_gdp_key_fallback():
    """Fallback to legacy 'GDP' key when 'GDPC1' is absent."""
    row = {"GDP": 0.035, "CPIAUCNS": 0.02}
    assert classify_regime(row) == "Goldilocks"


def test_all_regimes_covered():
    """Ensure we have at least one test for each of the 5 regimes."""
    regimes = set()
    test_cases = [
        {"GDPC1": 0.035, "CPIAUCNS": 0.02},  # Goldilocks
        {"GDPC1": 0.018, "CPIAUCNS": 0.026},  # Overheating
        {"GDPC1": 0.005, "CPIAUCNS": 0.04},  # Stagflation
        {"GDPC1": 0.018, "CPIAUCNS": 0.02},  # Reflation
        {"GDPC1": 0.005, "CPIAUCNS": 0.02},  # Deflation
    ]
    for case in test_cases:
        regimes.add(classify_regime(case))

    expected = {"Goldilocks", "Overheating", "Stagflation", "Reflation", "Deflation"}
    assert regimes == expected


# ----- Ambiguous zone tests (previously buggy) -----


def test_moderate_growth_moderate_inflation():
    """Real GDP 1.0-2.5% + CPI 2.5-3.0% → Overheating (moderate growth, rising prices)."""
    row = {"GDPC1": 0.018, "CPIAUCNS": 0.028}
    assert classify_regime(row) == "Overheating"


def test_weak_growth_moderate_inflation():
    """Real GDP <= 1.0% + CPI 2.5-3.0% (below INFLATION_HIGH) → Deflation."""
    row = {"GDPC1": 0.005, "CPIAUCNS": 0.028}
    assert classify_regime(row) == "Deflation"


def test_weak_growth_at_inflation_boundary():
    """Real GDP <= 1.0% + CPI exactly at INFLATION_HIGH → Stagflation."""
    row = {"GDPC1": 0.005, "CPIAUCNS": INFLATION_HIGH}
    assert classify_regime(row) == "Stagflation"


def test_high_growth_at_inflation_boundary():
    """Real GDP > 2.5% + CPI exactly at INFLATION_LOW → Overheating."""
    row = {"GDPC1": 0.035, "CPIAUCNS": INFLATION_LOW}
    assert classify_regime(row) == "Overheating"


def test_growth_at_low_boundary_low_inflation():
    """Real GDP exactly at GROWTH_LOW + low CPI → Deflation (<= boundary)."""
    row = {"GDPC1": GROWTH_LOW, "CPIAUCNS": 0.01}
    assert classify_regime(row) == "Deflation"


def test_growth_just_above_low_boundary():
    """Real GDP just above GROWTH_LOW + low CPI → Reflation."""
    row = {"GDPC1": GROWTH_LOW + 0.001, "CPIAUCNS": 0.01}
    assert classify_regime(row) == "Reflation"


# ----- Parametrized sweep -----


@pytest.mark.parametrize(
    "gdp, cpi, expected",
    [
        # Strong real growth zone (> 2.5%)
        (0.035, 0.01, "Goldilocks"),
        (0.035, 0.024, "Goldilocks"),
        (0.035, 0.025, "Overheating"),
        (0.035, 0.04, "Overheating"),
        # Moderate real growth zone (1.0% - 2.5%)
        (0.018, 0.01, "Reflation"),
        (0.018, 0.024, "Reflation"),
        (0.018, 0.025, "Overheating"),
        (0.018, 0.04, "Overheating"),
        # Weak real growth zone (<= 1.0%)
        (0.005, 0.01, "Deflation"),
        (0.005, 0.029, "Deflation"),
        (0.005, 0.03, "Stagflation"),
        (0.005, 0.05, "Stagflation"),
        # Negative values
        (-0.01, -0.01, "Deflation"),
        (-0.01, 0.05, "Stagflation"),
    ],
)
def test_regime_parametrized(gdp, cpi, expected):
    """Sweep Real GDP/CPI combinations to ensure full decision-tree coverage."""
    row = {"GDPC1": gdp, "CPIAUCNS": cpi}
    assert classify_regime(row) == expected
