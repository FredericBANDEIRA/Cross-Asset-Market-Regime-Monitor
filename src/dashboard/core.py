"""Core business logic — regime classification and data loading.

This module contains NO Streamlit or Plotly dependencies.
It can be imported by tests and scripts without side effects.
"""

import logging

import numpy as np
import pandas as pd

from dashboard.config import (
    DATA_DIR,
    DXY_WEIGHTS,
    GROWTH_HIGH,
    GROWTH_LOW,
    INFLATION_HIGH,
    INFLATION_LOW,
    USD_BASE_CURRENCIES,
    USD_QUOTE_CURRENCIES,
)

logger = logging.getLogger(__name__)


def classify_regime(row):
    """Determines regime based on Real GDP (GDPC1) and CPI YoY thresholds.

    Clean decision tree — every Real GDP / CPI combination maps to exactly one regime:

      Strong growth  (Real GDP > 2.5%):  Goldilocks  if CPI < 2.5%, else Overheating
      Moderate growth (1.0-2.5%):        Reflation   if CPI < 2.5%, else Overheating
      Weak growth    (Real GDP <= 1.0%): Deflation   if CPI < 3.0%, else Stagflation
    """
    g = row.get("GDPC1", row.get("GDP", 0))
    i = row.get("CPIAUCNS", 0)

    if g > GROWTH_HIGH:
        # Strong growth
        return "Goldilocks" if i < INFLATION_LOW else "Overheating"
    elif g > GROWTH_LOW:
        # Moderate growth
        return "Reflation" if i < INFLATION_LOW else "Overheating"
    else:
        # Weak growth (g <= GROWTH_LOW)
        return "Deflation" if i < INFLATION_HIGH else "Stagflation"


def _filter_regime_daily_returns(cum_returns, macro_yoy, selected_regime):
    """Return daily returns filtered strictly to days matching ``selected_regime``."""
    if (
        cum_returns.empty
        or macro_yoy is None
        or macro_yoy.empty
        or "Regime" not in macro_yoy.columns
    ):
        return pd.DataFrame(columns=cum_returns.columns)

    daily_ret = cum_returns.pct_change().dropna(how="all")
    if daily_ret.empty:
        return pd.DataFrame(columns=cum_returns.columns)

    regime_labels = macro_yoy["Regime"].reindex(daily_ret.index, method="ffill")
    return daily_ret.loc[regime_labels == selected_regime]


def compute_period_returns(
    cum_returns,
    *,
    start_dt=None,
    end_dt=None,
    macro_yoy=None,
    selected_regime="All",
):
    """Compute total compounded return per asset for a date window or regime.

    For ``selected_regime == "All"``, computes standard start-to-end return over
    ``[start_dt, end_dt]``. For a specific regime, filters *daily* returns to
    matching dates before compounding ``(1 + r).prod() - 1`` so intervening
    regimes are never included.
    """
    if cum_returns.empty:
        return pd.Series(dtype=float)

    if selected_regime == "All":
        window = cum_returns.loc[start_dt:end_dt]
        if len(window) < 2:
            return pd.Series(dtype=float)
        return (window.iloc[-1] / window.iloc[0]) - 1

    regime_ret = _filter_regime_daily_returns(cum_returns, macro_yoy, selected_regime)
    if regime_ret.empty:
        return pd.Series(dtype=float)
    return (1 + regime_ret).prod() - 1


def compute_regime_cumulative_returns(
    cum_returns,
    *,
    start_dt=None,
    end_dt=None,
    macro_yoy=None,
    selected_regime="All",
):
    """Build a cumulative wealth index (base 1.0) for a date window or regime.

    For ``selected_regime == "All"``, slices ``[start_dt, end_dt]`` and rebases
    the first observation to ``1.0``. For a specific regime, compounds only the
    daily returns occurring during that regime and leaves non-regime dates as
    ``NaN`` so charts break cleanly across gaps between episodes.
    """
    if cum_returns.empty:
        return pd.DataFrame(columns=cum_returns.columns)

    if selected_regime == "All":
        window = cum_returns.loc[start_dt:end_dt]
        if window.empty:
            return window
        return window / window.iloc[0]

    regime_ret = _filter_regime_daily_returns(cum_returns, macro_yoy, selected_regime)
    if regime_ret.empty:
        return pd.DataFrame(columns=cum_returns.columns)

    compounded = (1 + regime_ret).cumprod()
    span_index = cum_returns.loc[compounded.index[0] : compounded.index[-1]].index
    return compounded.reindex(span_index)


def compute_rolling_sharpe(cum_returns, *, rf_annual_pct=None, window=252):
    """Compute rolling annualized Sharpe ratio over excess daily returns.

    Parameters
    ----------
    cum_returns : pd.DataFrame
        Cumulative wealth index (or price levels) per asset.
    rf_annual_pct : pd.Series | None
        Annualized risk-free rate in percentage points (e.g. FRED ``DFF`` or
        ``DTB4WK`` where ``5.0`` means 5%/yr). Falls back to 0% if ``None``
        or empty.
    window : int
        Rolling trading-day window (default 252 = 1 year).
    """
    if cum_returns.empty:
        return pd.DataFrame(columns=cum_returns.columns)

    daily_ret = cum_returns.pct_change().dropna(how="all")
    if len(daily_ret) <= window:
        return pd.DataFrame(columns=cum_returns.columns)

    if rf_annual_pct is not None and not rf_annual_pct.dropna().empty:
        rf_daily = (
            rf_annual_pct.dropna()
            .reindex(daily_ret.index, method="ffill")
            .fillna(0.0)
            .div(100.0 * 252.0)
        )
        excess_ret = daily_ret.sub(rf_daily, axis=0)
    else:
        excess_ret = daily_ret

    rolling_mean = excess_ret.rolling(window).mean() * 252
    rolling_std = excess_ret.rolling(window).std() * np.sqrt(252)
    return (rolling_mean / rolling_std).replace([np.inf, -np.inf], np.nan).dropna(how="all")


def normalize_fx_to_usd_per_unit(fx_rates):
    """Normalize raw G10 FX spot rates to USD per 1 unit of foreign currency.

    USD-quote pairs (EUR, GBP, AUD, NZD) are kept as-is; USD-base pairs
    (JPY, CHF, CAD, NOK, SEK) are inverted (``1 / rate``) so that a rising
    value always represents foreign currency appreciation against the USD.
    """
    if fx_rates.empty:
        return fx_rates.copy()

    normalized = fx_rates.copy()
    for col in normalized.columns:
        if col in USD_BASE_CURRENCIES:
            normalized[col] = 1.0 / normalized[col].replace(0, np.nan)
    return normalized


def compute_dxy_contributions(fx_rates, *, start_dt=None, end_dt=None):
    """Compute exact log-return attribution of each DXY component (in %).

    Because ICE DXY is a geometric weighted index:
        ln(DXY_t / DXY_0) = sum_i s_i * w_i * ln(P_{i,t} / P_{i,0})
    where ``s_i = -1`` for USD-quote pairs (EUR, GBP) and ``+1`` for USD-base
    pairs (JPY, CAD, SEK, CHF).

    Returns a Series of log-return contributions in percentage points, sorted
    ascending. Returns an empty Series if fewer than 2 rows or no DXY pairs.
    """
    if fx_rates.empty:
        return pd.Series(dtype=float)

    dxy_ccys = [c for c in DXY_WEIGHTS if c in fx_rates.columns]
    if not dxy_ccys:
        return pd.Series(dtype=float)

    fx_period = fx_rates[dxy_ccys].loc[start_dt:end_dt].dropna(how="all")
    if len(fx_period) < 2:
        return pd.Series(dtype=float)

    log_returns = np.log(fx_period.iloc[-1] / fx_period.iloc[0])
    contributions = {}
    for ccy in dxy_ccys:
        w = DXY_WEIGHTS[ccy]
        lr = log_returns[ccy]
        if pd.isna(lr):
            continue
        sign = -1.0 if ccy in USD_QUOTE_CURRENCIES else 1.0
        contributions[ccy] = sign * w * lr * 100.0

    return pd.Series(contributions, dtype=float).sort_values()


def _read_data_file(name, *, index_col=0, parse_dates=True, **kwargs):
    """Read a data file, preferring Parquet over CSV for backward compatibility.

    Looks for ``<name>.parquet`` first; falls back to ``<name>.csv`` if the
    Parquet file does not exist.  Returns ``(DataFrame, path_used)``.
    """
    parquet_path = DATA_DIR / f"{name}.parquet"
    csv_path = DATA_DIR / f"{name}.csv"

    if parquet_path.exists():
        logger.debug("Loading %s (parquet)", name)
        return pd.read_parquet(parquet_path)
    elif csv_path.exists():
        logger.debug("Loading %s (csv fallback)", name)
        return pd.read_csv(
            csv_path, index_col=index_col, parse_dates=parse_dates, **kwargs
        )
    else:
        logger.warning("Data file not found: %s (.parquet or .csv)", name)
        return pd.DataFrame()


def load_and_clean_data():
    """Loads all datasets from the data/ directory and handles initial cleaning.

    Returns a tuple of DataFrames in a fixed order.  The YoY regime
    classification is computed here so it is covered by the Streamlit cache.
    """
    # 1. Macro Data: Load RAW levels
    try:
        macro_raw = _read_data_file("macro")
        macro_raw = macro_raw.apply(pd.to_numeric, errors="coerce").ffill().dropna()
        if "GDPC1" not in macro_raw.columns and "GDP" in macro_raw.columns:
            logger.warning(
                "Legacy nominal 'GDP' column found in macro data; "
                "re-run data_collection to fetch Real GDP ('GDPC1')."
            )
        logger.info("Macro data loaded: %d rows", len(macro_raw))
    except Exception as exc:
        logger.error("Failed to load macro data: %s", exc)
        macro_raw = pd.DataFrame()

    # Create growth index for visualization
    if not macro_raw.empty:
        macro_idx = (1 + macro_raw.pct_change().fillna(0)).cumprod()
    else:
        macro_idx = pd.DataFrame()

    # 2. Asset Data
    try:
        assets = _read_data_file("all_data")
        assets = assets.ffill().dropna()
        logger.info("Asset data loaded: %d rows, %d assets", len(assets), assets.shape[1])
    except Exception as exc:
        logger.error("Failed to load asset data: %s", exc)
        assets = pd.DataFrame()

    # 3. Volatility
    try:
        vola = _read_data_file("vix")
        vola = vola.ffill().dropna()
    except Exception as exc:
        logger.error("Failed to load VIX data: %s", exc)
        vola = pd.DataFrame()

    # 4. US Yields
    try:
        yields_us = _read_data_file("sovereign_yields")
        yields_us = yields_us.ffill().dropna()
    except Exception as exc:
        logger.error("Failed to load US yield data: %s", exc)
        yields_us = pd.DataFrame()

    # 5. ECB Yield Curves (optional)
    ecb_aaa = _read_data_file("ecb_yields_eurozone_aaa")
    ecb_all = _read_data_file("ecb_yields_eurozone_all")

    # 6. Futures Term Structure (optional — always CSV, mixed types)
    futures_path = DATA_DIR / "futures_term_structure.csv"
    futures_ts = pd.read_csv(futures_path) if futures_path.exists() else pd.DataFrame()

    # 7. Macro Indicators (optional)
    indicators = _read_data_file("macro_indicators")
    if not indicators.empty:
        indicators = indicators.ffill()

    # 8. G10 FX Rates (optional)
    fx_rates = _read_data_file("fx_rates")
    if not fx_rates.empty:
        fx_rates = fx_rates.ffill().dropna()

    # 9. G10 Short-Term Interest Rates (optional)
    short_rates = _read_data_file("short_rates")
    if not short_rates.empty:
        short_rates = short_rates.ffill()

    # 10. Compute YoY + Regime classification (cached with everything else)
    if not macro_raw.empty:
        macro_monthly = macro_raw.resample("ME").last()
        macro_yoy = macro_monthly.pct_change(12).dropna()
        macro_yoy["Regime"] = macro_yoy.apply(classify_regime, axis=1)
        # Reindex to daily for timeline display (forward-fill monthly regimes)
        macro_yoy = macro_yoy.reindex(macro_raw.index, method="ffill").dropna()
        logger.info(
            "Regime classification complete: %d days, current regime = %s",
            len(macro_yoy),
            macro_yoy["Regime"].iloc[-1] if not macro_yoy.empty else "N/A",
        )
    else:
        macro_yoy = pd.DataFrame()

    return (
        macro_raw,
        macro_idx,
        assets,
        vola,
        yields_us,
        ecb_aaa,
        ecb_all,
        futures_ts,
        indicators,
        fx_rates,
        short_rates,
        macro_yoy,
    )
