# Project 2: VFV Volatility Forecasting & Automated Data Pipeline

## Overview

This project started with a simple question: do common return-based technical indicators predict next-day returns of VFV (Vanguard S&P 500 Index ETF)? Rather than building a trading strategy, it tests signal versus noise with a disciplined, out-of-sample framework. They don't. The same kind of price-derived features do forecast next-week volatility, though, beating a baseline in 9 of 10 walk-forward years.

The project then turns the data pull into an automated pipeline: daily incremental ingestion, a DuckDB warehouse built in SQL, data quality checks, a pytest suite, a scheduled GitHub Actions run, and a live Streamlit dashboard.

---

## Project Structure

This project has two separate parts:

* **Part A: Analysis** (Notebooks 01–04). A research study on a fixed snapshot of VFV prices (`data/vfv_clean.csv`, January 2013 to February 2026), so its results are reproducible and do not change over time.
* **Part B: Data Pipeline** (`src/`, `tests/`, Notebook 05, `dashboard.py`). An automated pipeline that keeps VFV data up to date every trading day, checks its quality, and powers a live dashboard. It is independent of the analysis and does not change the notebooks' inputs or results.

---

# Part A: Analysis

## Research Questions

1. Do commonly used historical return-based indicators improve out-of-sample prediction of next-day returns relative to naive baseline models? (Notebook 03)
2. If returns are not predictable, is volatility? Can the same kind of price-derived features forecast the size of future moves? (Notebook 04)

---

## Data

*Part A uses the fixed snapshot in `data/vfv_clean.csv`.*

* **Asset:** VFV.TO (Vanguard S&P 500 Index ETF)
* **Source:** Yahoo Finance (via `yfinance`)
* **Frequency:** Daily adjusted closing prices
* **Time Range:** January 2013 – February 2026 (fixed snapshot)

Adjusted close prices are used to ensure that returns account for dividends and corporate actions.

---

## Target Variable

* **Next-day return**, defined as the percentage change in adjusted closing price from day *t* to day *t+1*

The target is constructed by shifting the daily return series backward by one day, ensuring that all predictive features are based solely on information available at time *t* and preventing look-ahead bias.

---

## Features

All features are derived from historical returns only and are intentionally kept simple to avoid feature bloat.

### Lagged Returns

* 1-day lagged return
* 5-day lagged return
* 10-day lagged return

### Rolling Statistics

* 5-day rolling mean of returns
* 20-day rolling mean of returns
* 5-day rolling standard deviation (volatility proxy)
* 20-day rolling standard deviation (volatility proxy)

These features represent commonly cited price-based indicators that are frequently assumed to contain short-term predictive signal.

---

## Methodology

* Feature engineering uses only information available at time *t*
* Time-based train/test split (no random shuffling)
* Baseline model: predicts the mean of training-period returns
* Linear regression used for interpretability and transparency
* Performance evaluated using out-of-sample RMSE and MAE
* Walk-forward (expanding window) evaluation by year as a robustness check (Notebook 04)

This setup mirrors a realistic forecasting scenario and avoids data leakage.

---

## Results

The linear regression model does **not** demonstrate a meaningful improvement over the baseline model. While the RMSE is numerically slightly lower than the baseline, the difference is negligible relative to the scale and inherent volatility of daily returns. In practical terms, the change is indistinguishable from noise.

The MAE of the linear regression model is slightly worse than the baseline, further reinforcing the conclusion that the engineered historical return features do not add reliable predictive value for next-day returns.

---

## Volatility Forecasting (Notebook 04)

Notebook 04 keeps the same data, the same no-look-ahead feature rules and the same chronological 80/20 split, but changes the target to **realized volatility over the next 5 trading days**. Features follow the HAR volatility model: today's absolute return and 5, 20 and 60-day rolling volatility. A 5-day gap separates train and test so no training target overlaps the test period.

| Question | Model vs training-mean baseline (test set) | Walk-forward years beating baseline |
|---|---|---|
| Next-day return | RMSE 0.00907 vs 0.00908 (no meaningful change) | 2 of 10 (median R² ≈ -0.02) |
| 5-day volatility | RMSE 0.00479 vs 0.00559 (**14% lower**, R² ≈ 0.27) | 9 of 10 (median R² ≈ 0.24) |

The volatility model also beats a persistence baseline (last 20-day volatility), which improves on the mean by only about 1%. A walk-forward evaluation (re-fit each year on all prior data, test on the next year) confirms the result holds across market regimes rather than depending on one test period. The model tracks the level of volatility well but lags sudden shocks such as April 2025.

---

## Key Findings

* Daily VFV returns are highly noisy and centered near zero
* Simple lagged returns and rolling statistics fail to outperform a naive mean-based predictor
* Linear regression predictions shrink toward the mean and fail to capture extreme return movements
* Apparent patterns in historical price data do not translate into actionable short-term predictive power when evaluated rigorously out of sample
* The same simple linear regression, using the same kind of inputs, **does** forecast next-week volatility, explaining about a quarter of its variation out of sample

Past prices carry almost no information about the direction of tomorrow's move, but real and stable information about how large future moves will be. The difference comes from the target, not the model.

---

## Limitations

* Daily equity returns exhibit extremely low signal-to-noise ratios
* Linear models cannot capture complex nonlinear dynamics
* Small statistical improvements may not translate into economically meaningful gains
* The analysis is limited to a single ETF and asset class

---

## Next Steps

* Compare the HAR-style volatility model against a GARCH benchmark
* Add the VIX as an external volatility feature
* Explore return direction as a classification target
* Extend the analysis to additional ETFs or asset classes

---

# Part B: Data Pipeline

**Live dashboard: [vfv-pipeline.streamlit.app](https://vfv-pipeline.streamlit.app/)**

![VFV pipeline dashboard](images/dashboard.png)

Part B turns the one-off data pull from Notebook 01 into a repeatable, tested and automated pipeline. It stores its own data (`data/raw/vfv_prices.parquet`) and runs to the latest trading day.

### Components

1. **Ingest** (`src/ingest.py`): downloads daily VFV.TO prices from Yahoo Finance into `data/raw/vfv_prices.parquet`. Loads are incremental (only new dates are fetched) and idempotent (re-running never creates duplicates).
2. **Transform** (`src/transform.py`, SQL in `src/sql/`): loads the raw file into DuckDB and builds three layers: `raw_prices` (as downloaded), `clean_prices` (typed, de-duplicated, validated) and `features` (returns, targets, lags and rolling statistics via window functions).
3. **Validate**: data quality checks (duplicate dates, invalid prices, extreme moves, missing-data gaps, stale data) stop the pipeline on bad data.
4. **Test** (`tests/`): pytest suite using synthetic data. It checks that SQL features match the original pandas calculations, that no feature uses future data, that duplicates and invalid prices are handled, that each quality check catches the problem it targets, and that ingestion is incremental and idempotent.
5. **Automate** (`.github/workflows/project-2-pipeline.yml`): GitHub Actions runs the tests on every code change and, every weekday after the Toronto market closes, ingests new prices, rebuilds the database with quality checks and commits the updated raw data.
6. **Dashboard** (`dashboard.py`): a Streamlit app showing the latest price, a next-week volatility forecast from the Notebook 04 model, a year-by-year out-of-sample track record, and pipeline health (latest data, quality check results).

Notebook 05 walks through the same pipeline step by step with explanations.

The dashboard refits the Notebook 04 model on the pipeline's up-to-date data, so its figures (for example, the out-of-sample R² for 2026) can differ from the fixed results reported in Part A.

### Running it

```bash
pip install -r requirements.txt
python src/ingest.py       # update raw data
python src/transform.py    # build data/vfv.duckdb and run quality checks
pytest                     # run tests
streamlit run dashboard.py # open the dashboard
```
