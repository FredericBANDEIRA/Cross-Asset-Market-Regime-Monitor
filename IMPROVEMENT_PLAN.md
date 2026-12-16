# Cross-Asset Market Regime Monitor — Improvement Plan

Actionable backlog broken into small, self-contained tasks based on a full codebase review. Each task is scoped to be implemented and tested independently.

---

## Phase 1: Bugs & Quantitative Fixes (High Priority)

- [x] **1.1 Fix regime-filtered return calculation (Overview & Equities)**

  - **Files**: `app.py`, `src/dashboard/charts/overview.py`, `src/dashboard/charts/equities.py`
  - **Problem**: Slicing cumulative returns on non-contiguous regime dates causes `(end / start) - 1` and rebased charts to include returns from *other* regimes in between.
  - **Done when**: Daily returns are filtered to regime dates *before* compounding (`(1 + r).prod() - 1` for the heatmap and compounded regime-only series or segmented traces for the chart), and unit tests cover non-contiguous regime windows.
- [x] **1.2 Switch regime growth axis from Nominal GDP (`GDP`) to Real GDP (`GDPC1`)**

  - **Files**: `src/dashboard/data_collection.py`, `src/dashboard/config.py`, `src/dashboard/core.py`, `src/dashboard/charts/macro.py`, `tests/test_regime.py`
  - **Problem**: Nominal `GDP` embeds inflation, pushing stagflation periods into overheating.
  - **Done when**: Pipeline fetches `GDPC1`, `GROWTH_HIGH` / `GROWTH_LOW` are recalibrated on Real GDP YoY history, labels reflect Real GDP, and regime tests pass.
- [x] **1.3 Include risk-free rate in Rolling Sharpe Ratio**

  - **Files**: `src/dashboard/charts/equities.py`, `app.py`, `tests/test_charts_smoke.py`
  - **Problem**: Rolling Sharpe assumes `rf = 0`, overstating risk-adjusted returns in higher-rate regimes.
  - **Done when**: Excess returns subtract daily `DFF` (or `DTB4WK` from `yields_us`) divided by `252`, with graceful fallback to `0` if unavailable.
- [x] **1.4 Standardize FX quote convention to "Currency vs USD"**

  - **Files**: `src/dashboard/charts/fx.py`, `src/dashboard/config.py`
  - **Problem**: USD-base pairs (`JPY`, `CHF`, `CAD`, `NOK`, `SEK`) and USD-quote pairs (`EUR`, `GBP`, `AUD`, `NZD`) are ranked and plotted together without inverting USD-base pairs.
  - **Done when**: All G10 pairs are normalized so positive return always means foreign currency appreciation vs USD (matching the Cross Rates Matrix convention).
- [x] **1.5 Use exact log-return attribution for DXY components**

  - **Files**: `src/dashboard/charts/fx.py`
  - **Problem**: Linear weighted percentage changes diverge from ICE DXY's geometric formula over longer windows.
  - **Done when**: DXY component contributions use `w * ln(P_t / P_0)` (with sign inversion for USD-quote pairs).
- [x] **1.6 Rename "Term Premium Estimate" & optionally add true term premium**

  - **Files**: `src/dashboard/charts/fixed_income.py`, `src/dashboard/data_collection.py`
  - **Problem**: `current_curve - past_curve` is a 1Y yield curve shift, not a term premium estimate.
  - **Done when**: Existing bar chart is renamed to *"1Y Yield Curve Shift (pp)"*, and FRED `THREEFYTP10` (Kim–Wright 10Y Term Premium) is optionally added as a dedicated series.

---

## Phase 2: Data Pipeline Reliability & Accuracy

- [ ] **2.1 Prevent empty DataFrames from overwriting existing Parquet/CSV files**

  - **Files**: `src/dashboard/data_collection.py`, `tests/test_data_collection.py`
  - **Problem**: `all_data.parquet`, `sovereign_yields.parquet`, and `futures_term_structure.csv` are written unconditionally even if a fetch fails.
  - **Done when**: Every write in `run_pipeline()` and `run_pipeline_quick()` checks `if not df.empty:` (and logs a warning + preserves the last good file on failure).
- [ ] **2.2 Preserve pre-2003 asset history in `process_returns()`**

  - **Files**: `src/dashboard/data_collection.py`, `tests/test_data_collection.py`
  - **Problem**: Global `cleaned.dropna()` truncates all assets to `2003-12-05` because `TIP` launched then.
  - **Done when**: Returns and cumulative wealth indices are computed per column without dropping earlier rows across all assets, preserving 2000–2003 history (including the 2001 recession).
- [ ] **2.3 Fix `END_DATE` evaluation and yfinance exclusive end date**

  - **Files**: `src/dashboard/config.py`, `src/dashboard/data_collection.py`
  - **Problem**: `END_DATE` is frozen at import time and `yf.download(..., end=END_DATE)` excludes the end date itself.
  - **Done when**: Fetch date is computed dynamically at runtime and includes the latest available trading day.
- [ ] **2.4 Refresh stale datasets & re-enable GitHub Actions schedule**

  - **Files**: `data/*`, `.github/workflows/daily_refresh.yml`
  - **Problem**: Committed data ends at `2026-07-17` (scheduled workflow paused due to repo inactivity).
  - **Done when**: Full pipeline runs cleanly locally or via `workflow_dispatch`, and daily schedule is active again.

---

## Phase 3: Engineering, CI & Code Hygiene

- [ ] **3.1 Replace 12-element tuple unpack with a `MarketData` dataclass**

  - **Files**: `src/dashboard/core.py`, `app.py`, `tests/test_core.py`
  - **Done when**: `load_and_clean_data()` returns a typed `@dataclass` (`MarketData`) instead of a positional 12-tuple.
- [ ] **3.2 Add GitHub Actions CI workflow (`pytest` + `ruff`)**

  - **Files**: `.github/workflows/ci.yml`, `pyproject.toml`
  - **Done when**: `ruff` is added to dev dependencies, lint/format rules are configured in `pyproject.toml`, and `ci.yml` runs `ruff check` and `pytest` on push and PR.
- [ ] **3.3 Update deprecated Streamlit parameters & table widths**

  - **Files**: `src/dashboard/charts/*.py`, `app.py`
  - **Done when**: Replace deprecated `use_container_width=True` with `width="stretch"` where supported by Streamlit 1.54+, and remove hardcoded `width=900` in `overview.py`.
- [ ] **3.4 Sync docs, version string, and repo hygiene**

  - **Files**: `README.md`, `app.py`, `pyproject.toml`, `.gitignore`
  - **Done when**: `README.md` reflects `.parquet` files and updated regime model; `app.py` version matches `pyproject.toml` (read dynamically via `importlib.metadata`); `git_routine.txt` is removed or gitignored.

---

## Phase 4: High-Impact Feature Upgrades

- [ ] **4.1 Expand Regime Summary Statistics table**

  - **Files**: `src/dashboard/charts/overview.py`, `src/dashboard/core.py`
  - **Scope**: Add metric selector or tabs for **Annualized Return**, **Annualized Volatility**, **Sharpe Ratio**, **Max Drawdown**, **Positive-Month Hit Rate**, and **Sample Size (`N` months)** per regime.
- [ ] **4.2 Add Regime Transition Matrix & Current Regime Duration**

  - **Files**: `src/dashboard/core.py`, `src/dashboard/charts/overview.py`
  - **Scope**: Empirical monthly Markov transition matrix heatmap (`P(Regime_t+1 | Regime_t)`) plus a KPI/callout showing how long the economy has been in the current regime vs historical average duration.
- [ ] **4.3 Add Regime-Conditioned Correlation Matrix comparison**

  - **Files**: `src/dashboard/charts/overview.py`
  - **Scope**: Allow comparing correlations in the *selected/current regime* vs *full history* (or plotting the difference matrix to highlight Stock–Bond correlation flips).
- [ ] **4.4 Add Underwater Drawdown chart & optional Regime Shading overlay**

  - **Files**: `src/dashboard/charts/equities.py`, `src/dashboard/charts/macro.py`
  - **Scope**: Drawdown chart for selected assets + a sidebar toggle to overlay semi-transparent regime background bands on time-series charts.
- [ ] **4.5 Add alternative regime models (Rate-of-Change Quad & HMM)**

  - **Files**: `src/dashboard/core.py`, `src/dashboard/data_collection.py`, `app.py`
  - **Scope**: Sidebar selector to switch between:
    1. *Threshold Model* (Real GDP + CPI/Core PCE levels)
    2. *Momentum Quad* (Growth acceleration × Inflation acceleration using monthly proxies like `INDPRO` + `PCEPILFE`)
    3. *Probabilistic HMM* (2–4 state Gaussian HMM outputting regime probabilities).
