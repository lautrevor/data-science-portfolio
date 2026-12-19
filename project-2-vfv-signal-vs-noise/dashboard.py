"""VFV pipeline dashboard.

Shows the latest VFV prices, a next-week volatility forecast from the
HAR-style model in Notebook 04, and the health of the data pipeline.

Run locally:
    streamlit run dashboard.py
"""
import sys
from pathlib import Path

import altair as alt
import duckdb
import numpy as np
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "src"))
import transform  # noqa: E402

TRADING_DAYS = 252
VOL_FEATURES = ["abs_return_1", "vol_5", "vol_20", "vol_60"]

st.set_page_config(page_title="VFV Pipeline Dashboard", layout="wide")


@st.cache_data(ttl=3600)
def load_data():
    """Rebuild the database in memory from the raw file and run quality checks."""
    con = duckdb.connect()
    transform.load_raw(con, transform.RAW_PATH)
    transform.run_sql_file(con, "clean_prices.sql")
    try:
        checks = transform.check_quality(con)
        error = None
    except ValueError as exc:
        checks, error = None, str(exc)
    transform.run_sql_file(con, "features.sql")

    features = con.execute("SELECT * FROM features ORDER BY date").df()
    meta = con.execute("""
        SELECT COUNT(*) AS n_rows, MIN(Date) AS first_date, MAX(Date) AS last_date,
               MAX(ingested_at) AS last_ingested
        FROM raw_prices
    """).df().iloc[0]
    con.close()
    features["date"] = pd.to_datetime(features["date"])
    return features, meta, checks, error


def fit_har(train):
    """Least-squares fit of next-week volatility on the HAR-style features."""
    X = np.column_stack([np.ones(len(train)), train[VOL_FEATURES].to_numpy()])
    coef, *_ = np.linalg.lstsq(X, train["future_vol_5"].to_numpy(), rcond=None)
    return coef


def predict_har(coef, df):
    X = np.column_stack([np.ones(len(df)), df[VOL_FEATURES].to_numpy()])
    return X @ coef


def annualize(daily_vol):
    return daily_vol * np.sqrt(TRADING_DAYS)


features, meta, checks, quality_error = load_data()
modelable = features.dropna(subset=VOL_FEATURES + ["future_vol_5"])
latest = features.dropna(subset=VOL_FEATURES).iloc[-1]

# Current forecast: fit on every complete week, predict from the latest day
coef_all = fit_har(modelable)
forecast = predict_har(coef_all, latest.to_frame().T)[0]
long_run = modelable["future_vol_5"].mean()

# Out-of-sample check: each year, fit on all earlier data and forecast that year
def walk_forward_by_year(df, min_train_years=3, min_test_days=60):
    years = sorted(df["date"].dt.year.unique())[min_train_years:]
    rows, holdouts = [], []
    for year in years:
        test = df[df["date"].dt.year == year]
        if len(test) < min_test_days:
            continue
        train = df[df["date"] < test["date"].min()].iloc[:-5]   # 5-day gap: no overlapping targets
        pred = predict_har(fit_har(train), test)
        mse_model = ((test["future_vol_5"] - pred) ** 2).mean()
        mse_mean = ((test["future_vol_5"] - train["future_vol_5"].mean()) ** 2).mean()
        rows.append({"year": str(year), "R²": 1 - mse_model / mse_mean})
        holdouts.append(test.assign(forecast=pred))
    return pd.DataFrame(rows), pd.concat(holdouts)


yearly, holdout = walk_forward_by_year(modelable)
recent = holdout[holdout["date"] > holdout["date"].max() - pd.DateOffset(years=1)]

# --- Header -------------------------------------------------------------------
st.title("VFV Pipeline Dashboard")
st.caption(
    "Vanguard S&P 500 Index ETF (VFV.TO). Data refreshed every weekday by a GitHub Actions pipeline: "
    "Yahoo Finance → raw Parquet → DuckDB (clean and feature layers) → quality checks."
)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Last close", f"${latest['adj_close']:.2f}", f"{latest['ret']:+.2%}",
          help=f"Adjusted close on {latest['date']:%b %d, %Y}")
c2.metric("Volatility, last 20 days", f"{annualize(latest['vol_20']):.1%}", help="Annualized")
c3.metric("Forecast, next 5 days", f"{annualize(forecast):.1%}",
          f"{(annualize(forecast) - annualize(long_run)) * 100:+.1f} pts vs long-run average", delta_color="inverse",
          help="HAR-style regression from Notebook 04, annualized")
c4.metric("Pipeline status", "Healthy" if quality_error is None else "Check failed",
          help="Result of the automated data quality checks")

# --- Charts -------------------------------------------------------------------
years = st.sidebar.slider("Years of history", 1, int(features["date"].dt.year.nunique()), 3)
view = features[features["date"] >= features["date"].max() - pd.DateOffset(years=years)]

st.subheader("Price")
st.altair_chart(
    alt.Chart(view).mark_line().encode(
        x=alt.X("date:T", title=None),
        y=alt.Y("adj_close:Q", title="Adjusted close (CAD)", scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("date:T"), alt.Tooltip("adj_close:Q", format="$.2f")],
    ).properties(height=280),
    width="stretch",
)

st.subheader("Volatility (annualized)")
vol_view = view.assign(**{
    "20-day": annualize(view["vol_20"]),
    "60-day": annualize(view["vol_60"]),
}).melt("date", value_vars=["20-day", "60-day"], var_name="Window", value_name="Volatility")
st.altair_chart(
    alt.Chart(vol_view).mark_line().encode(
        x=alt.X("date:T", title=None),
        y=alt.Y("Volatility:Q", axis=alt.Axis(format="%")),
        color=alt.Color("Window:N", title=None),
        tooltip=[alt.Tooltip("date:T"), "Window:N", alt.Tooltip("Volatility:Q", format=".1%")],
    ).properties(height=280),
    width="stretch",
)

st.subheader("How good is the forecast?")
wins = int((yearly["R²"] > 0).sum())
latest_year = yearly.iloc[-1]
st.write(
    f"Each year, the model is refit on all earlier data and tested on that year, which it has never seen. "
    f"R² above 0 means it beat always predicting the historical average. "
    f"It beat the average in **{wins} of {len(yearly)} years**. "
    f"In {latest_year['year']} so far its R² is **{latest_year['R²']:.2f}**."
)
left, right = st.columns([2, 3])
left.altair_chart(
    alt.Chart(yearly).mark_bar().encode(
        x=alt.X("year:O", title=None),
        y=alt.Y("R²:Q", title="Out-of-sample R²"),
        color=alt.condition("datum['R²'] > 0", alt.value("#1f77b4"), alt.value("#d62728")),
        tooltip=["year:O", alt.Tooltip("R²:Q", format=".2f")],
    ).properties(height=280, title="R² by year"),
    width="stretch",
)
oos = recent.assign(
    Actual=annualize(recent["future_vol_5"]), Forecast=annualize(recent["forecast"])
).melt("date", value_vars=["Actual", "Forecast"], var_name="Series", value_name="Volatility")
right.altair_chart(
    alt.Chart(oos).mark_line(strokeWidth=1.5).encode(
        x=alt.X("date:T", title=None),
        y=alt.Y("Volatility:Q", title="Next-5-day volatility", axis=alt.Axis(format="%")),
        color=alt.Color("Series:N", title=None),
        tooltip=[alt.Tooltip("date:T"), "Series:N", alt.Tooltip("Volatility:Q", format=".1%")],
    ).properties(height=280, title="Last 12 months: forecast vs actual"),
    width="stretch",
)

# --- Pipeline health ----------------------------------------------------------
st.subheader("Pipeline health")
h1, h2, h3 = st.columns(3)
h1.metric("Trading days stored", f"{int(meta['n_rows']):,}")
h2.metric("Latest trading day", f"{pd.Timestamp(meta['last_date']):%b %d, %Y}")
h3.metric("Last ingested", f"{pd.Timestamp(meta['last_ingested']):%b %d, %Y}")

if quality_error is None:
    st.dataframe(
        pd.DataFrame({"Check": list(checks), "Failing rows": list(checks.values()),
                      "Status": ["Pass"] * len(checks)}),
        hide_index=True, width="stretch",
    )
else:
    st.error(quality_error)

st.caption("Source code and analysis: github.com/lautrevor/data-science-portfolio (Project 2)")
