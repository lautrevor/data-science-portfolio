"""Tests for the ingest and transform steps, using synthetic price data."""
from datetime import date

import duckdb
import numpy as np
import pandas as pd
import pytest

import ingest
import transform

N_DAYS = 120
LAST_DAY = pd.Timestamp("2026-06-30")


def make_raw(n_days=N_DAYS, seed=0):
    """Synthetic raw prices shaped like the output of ingest.fetch()."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end=LAST_DAY, periods=n_days)
    adj = 100 * np.cumprod(1 + rng.normal(0, 0.01, n_days))
    return pd.DataFrame({
        "Date": dates,
        "Adj Close": adj,
        "Close": adj,
        "High": adj * 1.01,
        "Low": adj * 0.99,
        "Open": adj,
        "Volume": rng.integers(1_000, 50_000, n_days),
        "ticker": "VFV.TO",
        "ingested_at": pd.Timestamp("2026-07-01", tz="UTC"),
    })


def build_tables(raw, tmp_path, run_checks=False):
    """Load `raw` into an in-memory database and build the clean and features layers."""
    raw_path = tmp_path / "raw.parquet"
    raw.to_parquet(raw_path, index=False)
    con = duckdb.connect()
    transform.load_raw(con, raw_path)
    transform.run_sql_file(con, "clean_prices.sql")
    if run_checks:
        transform.check_quality(con, today=LAST_DAY.date())
    transform.run_sql_file(con, "features.sql")
    return con


# --- transform -------------------------------------------------------------

def test_build_runs_end_to_end(tmp_path):
    raw_path = tmp_path / "raw.parquet"
    make_raw().to_parquet(raw_path, index=False)
    counts = transform.build(raw_path, tmp_path / "test.duckdb", today=LAST_DAY.date())
    assert counts == {"raw_prices": N_DAYS, "clean_prices": N_DAYS, "features": N_DAYS}


def test_duplicates_keep_latest_ingest(tmp_path):
    raw = make_raw()
    reloaded = raw.tail(1).copy()
    reloaded["Adj Close"] *= 1.001
    reloaded["ingested_at"] = pd.Timestamp("2026-07-02", tz="UTC")
    con = build_tables(pd.concat([raw, reloaded]), tmp_path)

    rows = con.execute("SELECT adj_close FROM clean_prices WHERE date = ?", [LAST_DAY.date()]).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == pytest.approx(reloaded["Adj Close"].iloc[0])


def test_invalid_prices_are_removed(tmp_path):
    raw = make_raw()
    raw.loc[10, "Adj Close"] = 0
    raw.loc[11, "Adj Close"] = np.nan
    con = build_tables(raw, tmp_path)
    assert con.execute("SELECT COUNT(*) FROM clean_prices").fetchone()[0] == N_DAYS - 2


def test_features_match_pandas(tmp_path):
    con = build_tables(make_raw(), tmp_path)
    feat = con.execute("SELECT * FROM features ORDER BY date").df()

    r = feat["adj_close"].pct_change()
    expected = {
        "ret": r,
        "target_return": r.shift(-1),
        "future_vol_5": r[::-1].rolling(5).std()[::-1].shift(-1),
        "return_lag_1": r.shift(1),
        "return_lag_10": r.shift(10),
        "rolling_mean_20": r.rolling(20).mean(),
        "vol_5": r.rolling(5).std(),
        "vol_60": r.rolling(60).std(),
    }
    for col, values in expected.items():
        pd.testing.assert_series_equal(feat[col], values, check_names=False, rtol=1e-9, atol=1e-12)


def test_features_do_not_use_future_data(tmp_path):
    """Changing prices after a cutoff must not change any feature on or before it."""
    raw = make_raw()
    shocked = raw.copy()
    shocked.loc[shocked.index[-20:], ["Adj Close", "Close", "Open"]] *= 1.10
    shocked.loc[shocked.index[-20:], "High"] *= 1.10
    shocked.loc[shocked.index[-20:], "Low"] *= 1.10
    cutoff = raw["Date"].iloc[-21]

    feature_cols = ["ret", "return_lag_1", "return_lag_5", "return_lag_10", "abs_return_1",
                    "rolling_mean_5", "rolling_mean_20", "vol_5", "vol_20", "vol_60"]
    query = f"SELECT {', '.join(feature_cols)} FROM features WHERE date <= ? ORDER BY date"

    before = build_tables(raw, tmp_path).execute(query, [cutoff.date()]).df()
    after = build_tables(shocked, tmp_path).execute(query, [cutoff.date()]).df()
    pd.testing.assert_frame_equal(before, after)


@pytest.mark.parametrize("problem, expected_check", [
    ("extreme_move", "extreme daily moves"),
    ("gap", "gaps between trading days"),
    ("bad_range", "invalid prices"),
])
def test_quality_checks_catch_bad_data(tmp_path, problem, expected_check):
    raw = make_raw()
    if problem == "extreme_move":
        raw.loc[raw.index[50:], ["Adj Close", "Close", "Open", "High", "Low"]] *= 1.5
    elif problem == "gap":
        raw = raw.drop(raw.index[50:60])
    elif problem == "bad_range":
        raw.loc[50, "High"] = raw.loc[50, "Low"] * 0.5
    with pytest.raises(ValueError, match=expected_check):
        build_tables(raw, tmp_path, run_checks=True)


def test_quality_checks_flag_stale_data(tmp_path):
    con = build_tables(make_raw(), tmp_path)
    with pytest.raises(ValueError, match="stale data"):
        transform.check_quality(con, today=date(2026, 8, 1))


def test_quality_checks_pass_on_clean_data(tmp_path):
    con = build_tables(make_raw(), tmp_path)
    results = transform.check_quality(con, today=LAST_DAY.date())
    assert all(count == 0 for count in results.values())


# --- ingest ----------------------------------------------------------------

def fake_download(ticker, start, **kwargs):
    """Mimic yf.download: two column levels (Price, Ticker) and a Date index."""
    dates = pd.bdate_range(start, LAST_DAY, name="Date")
    columns = pd.MultiIndex.from_product([["Adj Close", "Close"], [ticker]], names=["Price", "Ticker"])
    return pd.DataFrame(np.ones((len(dates), 2)), index=dates, columns=columns)


@pytest.fixture
def ingest_env(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "RAW_PATH", tmp_path / "raw" / "prices.parquet")
    monkeypatch.setattr(ingest.yf, "download", fake_download)
    monkeypatch.setattr(ingest, "FIRST_DATE", "2026-01-01")
    return ingest.RAW_PATH


def test_fetch_flattens_columns(ingest_env):
    df = ingest.fetch("2026-06-01")
    assert list(df.columns) == ["Date", "Adj Close", "Close", "ticker", "ingested_at"]


def test_ingest_is_incremental_and_idempotent(ingest_env):
    ingest.main()
    first = pd.read_parquet(ingest_env)
    assert ingest.get_start_date() == "2026-07-01"

    ingest.main()
    second = pd.read_parquet(ingest_env)
    assert len(second) == len(first)
    assert not second["Date"].duplicated().any()
