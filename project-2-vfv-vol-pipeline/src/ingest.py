"""Ingest daily VFV.TO prices from Yahoo Finance into the raw data layer.

The raw layer stores prices exactly as downloaded, with no calculations,
so every downstream table can be rebuilt from it.

The load is incremental (only dates newer than the last stored date are
downloaded) and idempotent (re-running it never creates duplicate rows).

Usage:
    python src/ingest.py
"""
from pathlib import Path

import pandas as pd
import yfinance as yf

TICKER = "VFV.TO"
RAW_PATH = Path(__file__).parent.parent / "data" / "raw" / "vfv_prices.parquet"
FIRST_DATE = "2013-01-01"


def get_start_date() -> str:
    """Return the first date that still needs to be downloaded."""
    if not RAW_PATH.exists():
        return FIRST_DATE
    existing = pd.read_parquet(RAW_PATH)
    last = existing["Date"].max()
    return (last + pd.Timedelta(days=1)).strftime("%Y-%m-%d")


def fetch(start: str) -> pd.DataFrame:
    """Download daily prices from `start` onward."""
    df = yf.download(TICKER, start=start, auto_adjust=False, progress=False)
    if df.empty:
        return df
    # yfinance returns (Price, Ticker) column levels; keep the price names only
    df.columns = df.columns.get_level_values(0)
    df = df.reset_index()
    df["ticker"] = TICKER
    df["ingested_at"] = pd.Timestamp.now(tz="UTC")
    return df


def save(new: pd.DataFrame) -> None:
    """Append new rows to the raw file, keeping one row per trading day."""
    if RAW_PATH.exists():
        combined = pd.concat([pd.read_parquet(RAW_PATH), new])
    else:
        combined = new
    combined = combined.drop_duplicates(subset=["Date"], keep="last").sort_values("Date")
    RAW_PATH.parent.mkdir(parents=True, exist_ok=True)
    combined.to_parquet(RAW_PATH, index=False)


def main() -> None:
    start = get_start_date()
    new = fetch(start)
    print(f"Fetched {len(new)} new rows from {start}")
    if not new.empty:
        save(new)
        print(f"Saved to {RAW_PATH}")


if __name__ == "__main__":
    main()
