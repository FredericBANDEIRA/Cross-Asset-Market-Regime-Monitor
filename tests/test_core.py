"""Tests for core data loading and cleaning logic."""

import pandas as pd
import numpy as np
import pytest
from unittest.mock import patch, MagicMock
from pathlib import Path

from dashboard.core import (
    load_and_clean_data,
    classify_regime,
    compute_period_returns,
    compute_regime_cumulative_returns,
    compute_rolling_sharpe,
    normalize_fx_to_usd_per_unit,
    compute_dxy_contributions,
    _read_data_file,
)
from dashboard.config import DXY_WEIGHTS, G10_FX, USD_BASE_CURRENCIES, USD_QUOTE_CURRENCIES


# ----- _read_data_file tests -----


class TestReadDataFile:
    """Tests for the Parquet-first, CSV-fallback file reader."""

    def test_prefers_parquet_over_csv(self, tmp_path):
        """When both .parquet and .csv exist, should read .parquet."""
        dates = pd.date_range("2020-01-01", periods=5, freq="D")
        df_parquet = pd.DataFrame({"A": [1, 2, 3, 4, 5]}, index=dates)
        df_csv = pd.DataFrame({"A": [10, 20, 30, 40, 50]}, index=dates)

        df_parquet.to_parquet(tmp_path / "test.parquet")
        df_csv.to_csv(tmp_path / "test.csv")

        with patch("dashboard.core.DATA_DIR", tmp_path):
            result = _read_data_file("test")

        # Should read parquet values, not csv
        assert result["A"].iloc[0] == 1

    def test_falls_back_to_csv(self, tmp_path):
        """When only .csv exists (no .parquet), should read .csv."""
        dates = pd.date_range("2020-01-01", periods=5, freq="D")
        df = pd.DataFrame({"A": [10, 20, 30, 40, 50]}, index=dates)
        df.to_csv(tmp_path / "test.csv")

        with patch("dashboard.core.DATA_DIR", tmp_path):
            result = _read_data_file("test")

        assert result["A"].iloc[0] == 10

    def test_returns_empty_when_no_file(self, tmp_path):
        """When neither .parquet nor .csv exists, returns empty DataFrame."""
        with patch("dashboard.core.DATA_DIR", tmp_path):
            result = _read_data_file("nonexistent")

        assert result.empty


# ----- load_and_clean_data tests -----


class TestLoadAndCleanData:
    """Tests for the main data loader."""

    @pytest.fixture
    def mock_data_dir(self, tmp_path):
        """Create minimal data files in a temp directory."""
        dates = pd.date_range("2020-01-01", periods=500, freq="D")

        # Macro data — needs GDPC1, CPIAUCNS, VIXCLS
        macro = pd.DataFrame(
            {
                "GDPC1": np.linspace(20000, 22000, 500),
                "CPIAUCNS": np.linspace(250, 270, 500),
                "VIXCLS": np.random.uniform(15, 30, 500),
            },
            index=dates,
        )
        macro.to_parquet(tmp_path / "macro.parquet")

        # Asset data
        assets = pd.DataFrame(
            {
                "S&P 500": np.linspace(1.0, 1.5, 500),
                "Gold": np.linspace(1.0, 1.2, 500),
            },
            index=dates,
        )
        assets.to_parquet(tmp_path / "all_data.parquet")

        # VIX
        vix = pd.DataFrame({"VIXCLS": np.random.uniform(15, 30, 500)}, index=dates)
        vix.to_parquet(tmp_path / "vix.parquet")

        # US Yields
        yields_df = pd.DataFrame(
            {"DGS10": np.linspace(2.0, 4.0, 500), "DGS2": np.linspace(1.5, 3.5, 500)},
            index=dates,
        )
        yields_df.to_parquet(tmp_path / "sovereign_yields.parquet")

        return tmp_path

    def test_returns_correct_tuple_length(self, mock_data_dir):
        """load_and_clean_data should return a 12-element tuple."""
        with patch("dashboard.core.DATA_DIR", mock_data_dir):
            result = load_and_clean_data()

        assert isinstance(result, tuple)
        assert len(result) == 12

    def test_all_elements_are_dataframes(self, mock_data_dir):
        """Every element in the returned tuple should be a DataFrame."""
        with patch("dashboard.core.DATA_DIR", mock_data_dir):
            result = load_and_clean_data()

        for i, element in enumerate(result):
            assert isinstance(element, pd.DataFrame), f"Element {i} is {type(element)}"

    def test_macro_yoy_has_regime_column(self, mock_data_dir):
        """The macro_yoy DataFrame (last element) should have a Regime column."""
        with patch("dashboard.core.DATA_DIR", mock_data_dir):
            result = load_and_clean_data()

        macro_yoy = result[-1]  # Last element
        if not macro_yoy.empty:
            assert "Regime" in macro_yoy.columns

    def test_macro_yoy_regimes_are_valid(self, mock_data_dir):
        """All regime labels should be from the expected set."""
        valid_regimes = {"Goldilocks", "Overheating", "Stagflation", "Reflation", "Deflation"}
        with patch("dashboard.core.DATA_DIR", mock_data_dir):
            result = load_and_clean_data()

        macro_yoy = result[-1]
        if not macro_yoy.empty:
            actual_regimes = set(macro_yoy["Regime"].unique())
            assert actual_regimes.issubset(valid_regimes)

    def test_handles_missing_optional_files(self, mock_data_dir):
        """Should not crash when optional files (ECB, FX, etc.) are missing."""
        # mock_data_dir doesn't have ECB, FX, futures, indicators, short_rates
        with patch("dashboard.core.DATA_DIR", mock_data_dir):
            result = load_and_clean_data()

        # ECB, futures, indicators, FX, short_rates should be empty DataFrames
        ecb_aaa = result[5]
        ecb_all = result[6]
        futures = result[7]
        indicators = result[8]
        fx_rates = result[9]
        short_rates = result[10]

        assert ecb_aaa.empty
        assert ecb_all.empty
        assert futures.empty
        assert indicators.empty
        assert fx_rates.empty
        assert short_rates.empty

    def test_handles_corrupt_macro_file(self, tmp_path):
        """Should not crash if a required file is corrupt."""
        # Write garbage to macro file
        (tmp_path / "macro.csv").write_text("this,is,not,valid\ndata")

        # Write minimal asset data so it doesn't crash on that
        dates = pd.date_range("2020-01-01", periods=5, freq="D")
        assets = pd.DataFrame({"A": [1, 2, 3, 4, 5]}, index=dates)
        assets.to_parquet(tmp_path / "all_data.parquet")

        with patch("dashboard.core.DATA_DIR", tmp_path):
            result = load_and_clean_data()

        # Should return a tuple without crashing
        assert isinstance(result, tuple)
        assert len(result) == 12


# ----- Regime-filtered return calculation tests -----


class TestRegimeFilteredReturns:
    """Tests for compute_period_returns and compute_regime_cumulative_returns."""

    @pytest.fixture
    def non_contiguous_data(self):
        """Asset with +10% days in Goldilocks separated by -50% days in Stagflation."""
        dates = pd.date_range("2020-01-01", periods=7, freq="D")
        # Day 0: base 1.0
        # Day 1 (+10%, Goldilocks), Day 2 (+10%, Goldilocks)
        # Day 3 (-50%, Stagflation), Day 4 (-50%, Stagflation)
        # Day 5 (+10%, Goldilocks), Day 6 (+10%, Goldilocks)
        daily_returns_a = [0.0, 0.10, 0.10, -0.50, -0.50, 0.10, 0.10]
        daily_returns_b = [0.0, -0.05, -0.05, 0.20, 0.20, -0.05, -0.05]
        cum_returns = pd.DataFrame(
            {
                "AssetA": np.cumprod([1 + r for r in daily_returns_a]),
                "AssetB": np.cumprod([1 + r for r in daily_returns_b]),
            },
            index=dates,
        )
        macro_yoy = pd.DataFrame(
            {
                "Regime": [
                    "Goldilocks",
                    "Goldilocks",
                    "Goldilocks",
                    "Stagflation",
                    "Stagflation",
                    "Goldilocks",
                    "Goldilocks",
                ]
            },
            index=dates,
        )
        return cum_returns, macro_yoy

    def test_period_returns_excludes_intervening_regimes(self, non_contiguous_data):
        """Compounding Goldilocks days must ignore the -50% Stagflation crash in between."""
        cum_returns, macro_yoy = non_contiguous_data
        result = compute_period_returns(
            cum_returns, macro_yoy=macro_yoy, selected_regime="Goldilocks"
        )

        # Four +10% days -> 1.1^4 - 1 = 0.4641; four -5% days -> 0.95^4 - 1
        assert result["AssetA"] == pytest.approx(1.1**4 - 1)
        assert result["AssetB"] == pytest.approx(0.95**4 - 1)

    def test_period_returns_all_regime_uses_date_window(self, non_contiguous_data):
        """When selected_regime='All', computes standard start-to-end window return."""
        cum_returns, macro_yoy = non_contiguous_data
        result = compute_period_returns(
            cum_returns,
            start_dt=cum_returns.index[0],
            end_dt=cum_returns.index[2],
            macro_yoy=macro_yoy,
            selected_regime="All",
        )

        assert result["AssetA"] == pytest.approx(1.1**2 - 1)
        assert result["AssetB"] == pytest.approx(0.95**2 - 1)

    def test_period_returns_empty_for_missing_regime(self, non_contiguous_data):
        """Unmatched regime returns an empty Series."""
        cum_returns, macro_yoy = non_contiguous_data
        result = compute_period_returns(
            cum_returns, macro_yoy=macro_yoy, selected_regime="Deflation"
        )
        assert result.empty

    def test_cumulative_returns_compounds_only_regime_days_with_nan_gaps(
        self, non_contiguous_data
    ):
        """Regime cumulative curve excludes other regimes and leaves NaN gaps between episodes."""
        cum_returns, macro_yoy = non_contiguous_data
        curve = compute_regime_cumulative_returns(
            cum_returns, macro_yoy=macro_yoy, selected_regime="Goldilocks"
        )

        # Intervening Stagflation days (index 3 and 4) must be NaN
        assert curve.loc[cum_returns.index[3]].isna().all()
        assert curve.loc[cum_returns.index[4]].isna().all()

        # First and last valid points reflect only Goldilocks daily returns
        valid = curve.dropna()
        assert valid["AssetA"].iloc[0] == pytest.approx(1.1)
        assert valid["AssetA"].iloc[-1] == pytest.approx(1.1**4)
        assert valid["AssetB"].iloc[-1] == pytest.approx(0.95**4)

        # Matches compute_period_returns exactly
        period = compute_period_returns(
            cum_returns, macro_yoy=macro_yoy, selected_regime="Goldilocks"
        )
        assert (valid.iloc[-1] - 1).equals(period) or np.allclose(
            valid.iloc[-1] - 1, period
        )

    def test_cumulative_returns_all_regime_rebased_to_one(self, non_contiguous_data):
        """When selected_regime='All', series is sliced and rebased to 1.0."""
        cum_returns, macro_yoy = non_contiguous_data
        curve = compute_regime_cumulative_returns(
            cum_returns,
            start_dt=cum_returns.index[1],
            end_dt=cum_returns.index[3],
            macro_yoy=macro_yoy,
            selected_regime="All",
        )

        assert curve.iloc[0]["AssetA"] == pytest.approx(1.0)
        assert curve.iloc[-1]["AssetA"] == pytest.approx(1.1 * 0.5)
        assert not curve.isna().any().any()


# ----- Rolling Sharpe ratio tests -----


class TestRollingSharpe:
    """Tests for compute_rolling_sharpe with and without a risk-free rate."""

    def test_positive_rf_reduces_sharpe(self):
        """Subtracting a positive risk-free rate should lower the Sharpe ratio."""
        rng = np.random.default_rng(42)
        dates = pd.date_range("2020-01-01", periods=300, freq="B")
        daily_ret = rng.normal(0.0005, 0.01, size=300)
        cum = pd.DataFrame({"SPY": np.cumprod(1 + daily_ret)}, index=dates)
        rf_5pct = pd.Series(5.0, index=dates)  # 5% annualized

        sharpe_zero = compute_rolling_sharpe(cum, rf_annual_pct=None, window=60)
        sharpe_rf = compute_rolling_sharpe(cum, rf_annual_pct=rf_5pct, window=60)

        assert not sharpe_zero.empty
        assert not sharpe_rf.empty
        # With constant rf, excess std == raw std, so Sharpe drops by exactly 0.05 / ann_std
        assert (sharpe_rf["SPY"] < sharpe_zero["SPY"]).all()

        # Verify exact difference on last observation
        raw_window = cum["SPY"].pct_change().dropna().iloc[-60:]
        expected_drop = 0.05 / (raw_window.std() * np.sqrt(252))
        actual_drop = sharpe_zero["SPY"].iloc[-1] - sharpe_rf["SPY"].iloc[-1]
        assert actual_drop == pytest.approx(expected_drop, rel=1e-6)

    def test_fallback_to_zero_when_rf_empty(self):
        """Empty or all-NaN risk-free series should gracefully match rf=0."""
        rng = np.random.default_rng(7)
        dates = pd.date_range("2020-01-01", periods=100, freq="B")
        cum = pd.DataFrame({"SPY": np.cumprod(1 + rng.normal(0.0004, 0.01, 100))}, index=dates)

        sharpe_none = compute_rolling_sharpe(cum, rf_annual_pct=None, window=30)
        sharpe_empty = compute_rolling_sharpe(cum, rf_annual_pct=pd.Series(dtype=float), window=30)
        sharpe_nan = compute_rolling_sharpe(cum, rf_annual_pct=pd.Series(np.nan, index=dates), window=30)

        pd.testing.assert_frame_equal(sharpe_none, sharpe_empty)
        pd.testing.assert_frame_equal(sharpe_none, sharpe_nan)


# ----- FX normalization tests -----


class TestFxNormalization:
    """Tests for normalize_fx_to_usd_per_unit and G10 quote conventions."""

    def test_quote_convention_sets_cover_all_g10_currencies(self):
        """Every G10_FX currency should belong to exactly one convention set."""
        g10_codes = set(G10_FX.values())
        assert USD_QUOTE_CURRENCIES.isdisjoint(USD_BASE_CURRENCIES)
        assert USD_QUOTE_CURRENCIES | USD_BASE_CURRENCIES == g10_codes

    def test_inverts_usd_base_and_preserves_usd_quote(self):
        """USD-base pairs (JPY, CHF, etc.) are inverted; USD-quote pairs stay unchanged."""
        dates = pd.date_range("2020-01-01", periods=2, freq="D")
        raw = pd.DataFrame(
            {
                "EUR": [1.10, 1.21],  # EUR appreciated +10% vs USD
                "JPY": [100.0, 125.0],  # USDJPY rose -> JPY depreciated -20% vs USD
                "CHF": [1.00, 0.80],  # USDCHF fell -> CHF appreciated +25% vs USD
            },
            index=dates,
        )

        norm = normalize_fx_to_usd_per_unit(raw)
        returns = (norm.iloc[-1] / norm.iloc[0]) - 1

        assert returns["EUR"] == pytest.approx(0.10)
        assert returns["JPY"] == pytest.approx(-0.20)
        assert returns["CHF"] == pytest.approx(0.25)
        # Original DataFrame must not be mutated
        assert raw["JPY"].iloc[0] == 100.0

    def test_empty_fx_dataframe(self):
        """Empty FX DataFrame returns an empty DataFrame."""
        assert normalize_fx_to_usd_per_unit(pd.DataFrame()).empty


# ----- DXY log-return attribution tests -----


class TestDxyContributions:
    """Tests for exact geometric log-return DXY attribution."""

    def test_sum_matches_exact_ice_dxy_log_return(self):
        """Sum of component log contributions must exactly equal ln(DXY_t / DXY_0)."""
        dates = pd.date_range("2020-01-01", periods=2, freq="YS")
        fx = pd.DataFrame(
            {
                "EUR": [1.20, 1.00],  # EUR fell -> USD strengthened (+)
                "JPY": [105.0, 150.0],  # USDJPY rose -> USD strengthened (+)
                "GBP": [1.35, 1.25],  # GBP fell -> USD strengthened (+)
                "CAD": [1.28, 1.40],  # USDCAD rose -> USD strengthened (+)
                "SEK": [8.50, 10.50],  # USDSEK rose -> USD strengthened (+)
                "CHF": [0.90, 0.85],  # USDCHF fell -> USD weakened (-)
            },
            index=dates,
        )

        # Compute exact ICE DXY index at t=0 and t=1
        def ice_dxy(row):
            return (
                50.14348112
                * (row["EUR"] ** -DXY_WEIGHTS["EUR"])
                * (row["JPY"] ** DXY_WEIGHTS["JPY"])
                * (row["GBP"] ** -DXY_WEIGHTS["GBP"])
                * (row["CAD"] ** DXY_WEIGHTS["CAD"])
                * (row["SEK"] ** DXY_WEIGHTS["SEK"])
                * (row["CHF"] ** DXY_WEIGHTS["CHF"])
            )

        exact_dxy_0 = ice_dxy(fx.iloc[0])
        exact_dxy_1 = ice_dxy(fx.iloc[1])
        exact_log_pct = np.log(exact_dxy_1 / exact_dxy_0) * 100.0
        exact_simple_pct = (exact_dxy_1 / exact_dxy_0 - 1.0) * 100.0

        contrib = compute_dxy_contributions(fx)

        # Signs: EUR/JPY/GBP/CAD/SEK positive, CHF negative
        assert contrib["EUR"] > 0
        assert contrib["JPY"] > 0
        assert contrib["CHF"] < 0
        # Exact additive identity holds even for large multi-year moves
        assert contrib.sum() == pytest.approx(exact_log_pct, rel=1e-9)
        assert (np.exp(contrib.sum() / 100.0) - 1.0) * 100.0 == pytest.approx(
            exact_simple_pct, rel=1e-9
        )

    def test_empty_or_short_input_returns_empty(self):
        """Empty or single-row FX DataFrames return an empty Series."""
        assert compute_dxy_contributions(pd.DataFrame()).empty
        one_row = pd.DataFrame({"EUR": [1.1]}, index=pd.date_range("2020-01-01", periods=1))
        assert compute_dxy_contributions(one_row).empty
