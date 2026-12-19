"""VFV pipeline dashboard.

Shows the latest VFV prices, a next-week volatility forecast from the
HAR-style model in Notebook 04, the model's out-of-sample track record,
and the health of the data pipeline.

Run locally:
    streamlit run dashboard.py
"""
import sys
from html import escape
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

# Palette (light surface)
BLUE = "#257de0"
ORANGE = "#f47230"
RED = "#dc3c3d"
GREEN = "#0aac23"
INK = "#191919"
INK_2 = "#666666"
GRID = "#ececec"
SURFACE = "#ffffff"
PAGE = "#f6f7f9"

st.set_page_config(page_title="VFV Pipeline Dashboard", page_icon="📈", layout="wide")

st.markdown(f"""
<style>
  #MainMenu, footer, [data-testid="stToolbar"] {{ visibility: hidden; }}
  [data-testid="stAppViewContainer"] {{ background: {PAGE}; }}
  [data-testid="stHeader"] {{ background: transparent; }}
  .block-container {{ padding-top: 2rem; max-width: 1200px; }}
  h1, h2, h3, p, li, span, div {{ font-family: "Inter", -apple-system, "Segoe UI", sans-serif; }}

  .hero {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 1rem;
           flex-wrap: wrap; margin-bottom: 1.25rem; }}
  .hero h1 {{ font-size: 2rem; font-weight: 700; color: {INK}; margin: 0; padding: 0; }}
  .hero p {{ color: {INK_2}; margin: .35rem 0 0; font-size: .95rem; }}
  .pills {{ display: flex; gap: .5rem; flex-wrap: wrap; }}
  .pill {{ border-radius: 999px; padding: .3rem .75rem; font-size: .8rem; font-weight: 600;
           border: 1px solid {GRID}; background: {SURFACE}; color: {INK}; white-space: nowrap; }}
  .pill .dot {{ display: inline-block; width: .55rem; height: .55rem; border-radius: 50%;
                margin-right: .4rem; vertical-align: middle; }}

  .kpis {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }}
  @media (max-width: 900px) {{ .kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
  .card {{ background: {SURFACE}; border: 1px solid {GRID}; border-radius: 14px; padding: 1.1rem 1.25rem;
           box-shadow: 0 1px 2px rgba(16, 24, 40, .04); }}
  .card .label {{ color: {INK_2}; font-size: .8rem; font-weight: 600; text-transform: uppercase;
                  letter-spacing: .04em; }}
  .card .value {{ color: {INK}; font-size: 1.9rem; font-weight: 700; margin: .35rem 0 .2rem;
                  font-variant-numeric: tabular-nums; }}
  .card .sub {{ color: {INK_2}; font-size: .85rem; }}
  .up {{ color: {GREEN}; font-weight: 600; }}
  .down {{ color: {RED}; font-weight: 600; }}

  [class*="st-key-card"] {{ background: {SURFACE}; border: 1px solid {GRID} !important; border-radius: 14px;
                           box-shadow: 0 1px 2px rgba(16, 24, 40, .04); }}
  .section-note {{ color: {INK_2}; font-size: .9rem; margin: -.25rem 0 .5rem; }}

  .flow {{ display: flex; align-items: stretch; gap: .5rem; flex-wrap: wrap; margin: .5rem 0 1rem; }}
  .step {{ flex: 1 1 140px; background: {PAGE}; border: 1px solid {GRID}; border-radius: 12px;
           padding: .75rem .9rem; }}
  .step .name {{ font-weight: 700; color: {INK}; font-size: .9rem; }}
  .step .desc {{ color: {INK_2}; font-size: .8rem; margin-top: .2rem; }}
  .arrow {{ align-self: center; color: {INK_2}; font-size: 1.1rem; }}

  .stTabs [data-baseweb="tab-list"] {{ gap: .25rem; }}
  .stTabs [data-baseweb="tab"] {{ font-weight: 600; }}
</style>
""", unsafe_allow_html=True)


def chart_theme():
    return {
        "config": {
            "background": SURFACE,
            "font": "Inter, -apple-system, Segoe UI, sans-serif",
            "view": {"stroke": None},
            "axis": {
                "labelColor": INK_2, "titleColor": INK_2, "labelFontSize": 11, "titleFontSize": 11,
                "titleFontWeight": 500, "gridColor": GRID, "domain": False, "tickColor": GRID,
            },
            "axisX": {"grid": False, "domain": True, "domainColor": GRID},
            "legend": {"labelColor": INK, "labelFontSize": 12, "orient": "top", "title": None,
                       "symbolStrokeWidth": 3},
            "line": {"strokeWidth": 2},
        }
    }


alt.themes.register("vfv", chart_theme)
alt.themes.enable("vfv")


# --- Data and model -------------------------------------------------------------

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
    counts = {
        table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ["raw_prices", "clean_prices", "features"]
    }
    last_ingested = con.execute("SELECT MAX(ingested_at) FROM raw_prices").fetchone()[0]
    con.close()
    features["date"] = pd.to_datetime(features["date"])
    return features, counts, last_ingested, checks, error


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


def walk_forward_by_year(df, min_train_years=3, min_test_days=60):
    """Each year, fit on all earlier data and forecast that year."""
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
        rows.append({"year": str(year), "r2": 1 - mse_model / mse_mean})
        holdouts.append(test.assign(forecast=pred))
    return pd.DataFrame(rows), pd.concat(holdouts)


features, counts, last_ingested, checks, quality_error = load_data()
modelable = features.dropna(subset=VOL_FEATURES + ["future_vol_5"])
latest = features.dropna(subset=VOL_FEATURES).iloc[-1]

forecast = predict_har(fit_har(modelable), latest.to_frame().T)[0]
long_run = modelable["future_vol_5"].mean()
yearly, holdout = walk_forward_by_year(modelable)
recent = holdout[holdout["date"] > holdout["date"].max() - pd.DateOffset(years=1)]

healthy = quality_error is None
fc_ann, lr_ann, vol20_ann = annualize(forecast), annualize(long_run), annualize(latest["vol_20"])
one_year_ago = features[features["date"] <= latest["date"] - pd.DateOffset(years=1)].iloc[-1]
ret_1y = latest["adj_close"] / one_year_ago["adj_close"] - 1


def signed(value, fmt, good_when_up=True):
    cls = "up" if (value >= 0) == good_when_up else "down"
    arrow = "▲" if value >= 0 else "▼"
    return f'<span class="{cls}">{arrow} {format(abs(value), fmt)}</span>'


# --- Header ---------------------------------------------------------------------

status_pill = (
    f'<span class="pill"><span class="dot" style="background:{GREEN}"></span>Pipeline healthy</span>'
    if healthy else
    f'<span class="pill"><span class="dot" style="background:{RED}"></span>⚠ Quality check failed</span>'
)
st.markdown(f"""
<div class="hero">
  <div>
    <h1>VFV Volatility &amp; Pipeline Dashboard</h1>
    <p>Vanguard S&amp;P 500 Index ETF (VFV.TO) · refreshed every trading day by an automated data pipeline</p>
  </div>
  <div class="pills">
    <span class="pill">Data through {latest['date']:%b %d, %Y}</span>
    {status_pill}
  </div>
</div>
""", unsafe_allow_html=True)

regime = "above" if fc_ann > lr_ann else "below"
st.markdown(f"""
<div class="kpis">
  <div class="card">
    <div class="label">Last close</div>
    <div class="value">${latest['adj_close']:,.2f}</div>
    <div class="sub">{signed(latest['ret'], '.2%')} today · {signed(ret_1y, '.1%')} 1 yr</div>
  </div>
  <div class="card">
    <div class="label">Volatility · last 20 days</div>
    <div class="value">{vol20_ann:.1%}</div>
    <div class="sub">annualized, realized</div>
  </div>
  <div class="card">
    <div class="label">Forecast · next 5 days</div>
    <div class="value">{fc_ann:.1%}</div>
    <div class="sub">{signed((fc_ann - lr_ann) * 100, '.1f', good_when_up=False)} pts {regime} long-run avg ({lr_ann:.1%})</div>
  </div>
  <div class="card">
    <div class="label">Model track record</div>
    <div class="value">{int((yearly['r2'] > 0).sum())} / {len(yearly)}</div>
    <div class="sub">years beating the average forecast</div>
  </div>
</div>
""", unsafe_allow_html=True)

# --- Tabs -----------------------------------------------------------------------

tab_market, tab_forecast, tab_pipeline = st.tabs(["Market", "Volatility forecast", "Pipeline"])

with tab_market:
    span = st.segmented_control("Range", ["1Y", "3Y", "5Y", "All"], default="3Y",
                                label_visibility="collapsed")
    years_back = {"1Y": 1, "3Y": 3, "5Y": 5}.get(span)
    view = features if years_back is None else features[
        features["date"] >= features["date"].max() - pd.DateOffset(years=years_back)]

    hover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False)

    with st.container(border=True, key="card_1"):
        st.markdown("**Price** · adjusted close, CAD")
        lo, hi = view["adj_close"].min(), view["adj_close"].max()
        domain = [lo - (hi - lo) * 0.08, hi + (hi - lo) * 0.04]
        base = alt.Chart(view).encode(x=alt.X("date:T", title=None))
        area = base.mark_area(clip=True,
            line={"color": BLUE, "strokeWidth": 2},
            color=alt.Gradient(gradient="linear", x1=1, x2=1, y1=1, y2=0,
                               stops=[alt.GradientStop(color="white", offset=0),
                                      alt.GradientStop(color="#cce3fd", offset=1)]),
        ).encode(y=alt.Y("adj_close:Q", title=None, scale=alt.Scale(domain=domain, nice=False),
                         axis=alt.Axis(format="$,.0f")))
        points = base.mark_point(size=60, filled=True, color=BLUE, stroke="white", strokeWidth=2).encode(
            y="adj_close:Q", opacity=alt.condition(hover, alt.value(1), alt.value(0)))
        rule = base.mark_rule(color=INK_2, strokeDash=[3, 3]).encode(
            opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
            tooltip=[alt.Tooltip("date:T", title="Date"),
                     alt.Tooltip("adj_close:Q", title="Close", format="$,.2f"),
                     alt.Tooltip("ret:Q", title="Daily return", format="+.2%")],
        ).add_params(hover)
        st.altair_chart((area + points + rule).properties(height=320), width="stretch")

    with st.container(border=True, key="card_2"):
        st.markdown("**Realized volatility** · 20-day, annualized")
        vol = view.assign(vol=annualize(view["vol_20"]))
        vbase = alt.Chart(vol).encode(x=alt.X("date:T", title=None))
        vline = vbase.mark_line(color=BLUE).encode(
            y=alt.Y("vol:Q", title=None, axis=alt.Axis(format=".0%")))
        avg = alt.Chart(pd.DataFrame({"y": [lr_ann], "label": [f"Long-run avg {lr_ann:.0%}"]}))
        avg_rule = avg.mark_rule(color=INK_2, strokeDash=[4, 4]).encode(y="y:Q")
        avg_text = avg.mark_text(align="left", dx=4, dy=-7, color=INK_2, fontSize=11).encode(
            y="y:Q", x=alt.value(0), text="label:N")
        vpoints = vbase.mark_point(size=60, filled=True, color=BLUE, stroke="white", strokeWidth=2).encode(
            y="vol:Q", opacity=alt.condition(hover, alt.value(1), alt.value(0)))
        vrule = vbase.mark_rule(color=INK_2, strokeDash=[3, 3]).encode(
            opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
            tooltip=[alt.Tooltip("date:T", title="Date"), alt.Tooltip("vol:Q", title="20-day vol", format=".1%")],
        ).add_params(hover)
        st.altair_chart((vline + avg_rule + avg_text + vpoints + vrule).properties(height=240), width="stretch")

with tab_forecast:
    left, right = st.columns([3, 2], gap="medium")
    with left:
        with st.container(border=True, key="card_3"):
            st.markdown("**Forecast vs actual** · next-5-day volatility, last 12 months (out of sample)")
            oos = recent.assign(Actual=annualize(recent["future_vol_5"]),
                                Forecast=annualize(recent["forecast"]))
            long = oos.melt("date", value_vars=["Actual", "Forecast"], var_name="Series", value_name="Volatility")
            fhover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False)
            lines = alt.Chart(long).mark_line().encode(
                x=alt.X("date:T", title=None),
                y=alt.Y("Volatility:Q", title=None, axis=alt.Axis(format=".0%")),
                color=alt.Color("Series:N", scale=alt.Scale(domain=["Actual", "Forecast"], range=[BLUE, ORANGE])),
                strokeDash=alt.StrokeDash("Series:N", scale=alt.Scale(domain=["Actual", "Forecast"],
                                                                      range=[[1, 0], [5, 3]]), legend=None),
            )
            frule = alt.Chart(oos).mark_rule(color=INK_2, strokeDash=[3, 3]).encode(
                x="date:T",
                opacity=alt.condition(fhover, alt.value(0.6), alt.value(0)),
                tooltip=[alt.Tooltip("date:T", title="Date"),
                         alt.Tooltip("Actual:Q", format=".1%"), alt.Tooltip("Forecast:Q", format=".1%")],
            ).add_params(fhover)
            st.altair_chart((lines + frule).properties(height=320), width="stretch")
    with right:
        with st.container(border=True, key="card_4"):
            st.markdown("**Track record by year** · out-of-sample R²")
            bars = alt.Chart(yearly).mark_bar(cornerRadiusEnd=4, size=18).encode(
                x=alt.X("year:O", title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("r2:Q", title=None, axis=alt.Axis(format=".1f")),
                color=alt.condition("datum.r2 >= 0", alt.value(BLUE), alt.value(RED)),
                tooltip=[alt.Tooltip("year:O", title="Year"), alt.Tooltip("r2:Q", title="R²", format=".2f")],
            )
            zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=INK_2).encode(y="y:Q")
            st.altair_chart((bars + zero).properties(height=320), width="stretch")

    latest_year = yearly.iloc[-1]
    st.markdown(f"""
<div class="card" style="margin:.5rem 0 1rem">
  <div class="label">How to read this</div>
  <div class="sub" style="font-size:.92rem; line-height:1.55; margin-top:.4rem; color:{INK}">
    Each year the model is refit on all earlier data and tested on a year it has never seen.
    An R² above 0 means it beat simply predicting the historical average. It did so in
    <b>{int((yearly['r2'] > 0).sum())} of {len(yearly)}</b> years. In {latest_year['year']} its R² is
    <b>{latest_year['r2']:.2f}</b>: it tracks calm and rising-risk periods well but reacts late to
    sudden shocks. Volatility clusters, so recent turbulence predicts near-term turbulence. Daily returns
    themselves showed no predictable signal (Part A of this project).
  </div>
</div>
""", unsafe_allow_html=True)

with tab_pipeline:
    st.markdown(f"""
<div class="flow">
  <div class="step"><div class="name">Yahoo Finance</div><div class="desc">daily VFV.TO prices</div></div>
  <div class="arrow">→</div>
  <div class="step"><div class="name">Ingest</div><div class="desc">incremental, idempotent · Parquet</div></div>
  <div class="arrow">→</div>
  <div class="step"><div class="name">raw_prices</div><div class="desc">{counts['raw_prices']:,} rows · as downloaded</div></div>
  <div class="arrow">→</div>
  <div class="step"><div class="name">clean_prices</div><div class="desc">{counts['clean_prices']:,} rows · typed, de-duplicated</div></div>
  <div class="arrow">→</div>
  <div class="step"><div class="name">features</div><div class="desc">{counts['features']:,} rows · SQL window functions</div></div>
</div>
""", unsafe_allow_html=True)

    c1, c2 = st.columns([3, 2], gap="medium")
    with c1:
        with st.container(border=True, key="card_5"):
            st.markdown("**Data quality checks**")
            if healthy:
                table = pd.DataFrame({
                    "Check": [name.capitalize() for name in checks],
                    "Failing rows": list(checks.values()),
                    "Status": ["✅ Pass"] * len(checks),
                })
                st.dataframe(table, hide_index=True, width="stretch")
            else:
                st.error(escape(quality_error))
    with c2:
        with st.container(border=True, key="card_6"):
            st.markdown("**Schedule**")
            st.markdown(f"""
<div class="sub" style="color:{INK}; line-height:1.7; padding-bottom:.75rem">
  Runs every weekday after the Toronto market close via GitHub Actions:<br>
  tests → ingest → transform + quality checks → commit new data.<br><br>
  <span style="color:{INK_2}">Last ingested</span> &nbsp;<b>{pd.Timestamp(last_ingested):%b %d, %Y}</b><br>
  <span style="color:{INK_2}">Latest trading day</span> &nbsp;<b>{latest['date']:%b %d, %Y}</b>
</div>
""", unsafe_allow_html=True)

st.caption("Built with DuckDB, Streamlit and GitHub Actions · Source: github.com/lautrevor/data-science-portfolio (Project 2)")
