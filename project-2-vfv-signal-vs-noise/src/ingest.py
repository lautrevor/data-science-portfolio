"""Stage 1: ingest raw VFV prices from Yahoo Finance.

- Raw layer: store data exactly as downloaded (no calculations).
- Incremental: only download dates we don't already have.
- Idempotent: running twice in a row adds no duplicate rows.

Fill in every ___ before running:  python src/ingest.py
"""
from pathlib import Path

import pandas as pd
import yfinance as yf

TICKER = "VFV.TO"
RAW_PATH = Path(__file__).parent.parent / "data" / "raw" / "vfv_prices.parquet"
FIRST_DATE = "2013-01-01"


def get_start_date() -> str:
    """Return the first date we still need to download."""
    if not RAW_PATH.exists():
        return ___  # TODO: where should a first-ever run start?
    existing = pd.read_parquet(RAW_PATH)
    last = existing["Date"].___()  # TODO: latest date we already have
    return (last + pd.Timedelta(days=1)).strftime("%Y-%m-%d")


def fetch(start: str) -> pd.DataFrame:
    """Download prices from `start` onward and tidy the column headers."""
    df = yf.download(TICKER, start=start, auto_adjust=False, progress=False)
    if df.empty:
        return df
    # yfinance returns two header levels (Price, Ticker). Keep only the Price level.
    # This is what caused the junk "VFV.TO" row in data/vfv_clean.csv.
    df.columns = df.columns.___(0)  # TODO: which Index method returns one level's values?
    df = df.reset_index()
    df["ticker"] = TICKER
    df["ingested_at"] = pd.Timestamp.now(tz="UTC")  # lineage: when we loaded it
    return df


def save(new: pd.DataFrame) -> None:
    """Append new rows to the raw file without creating duplicates."""
    if RAW_PATH.exists():
        combined = pd.concat([pd.read_parquet(RAW_PATH), new])
    else:
        combined = new
    combined = combined.drop_duplicates(subset=[___], keep="last")  # TODO: what makes a row unique?
    combined = combined.sort_values("Date")
    RAW_PATH.parent.mkdir(parents=True, exist_ok=True)
    combined.to_parquet(RAW_PATH, index=False)


if __name__ == "__main__":
    start = get_start_date()
    new = fetch(start)
    print(f"Fetched {len(new)} new rows from {start}")
    if not new.empty:
        save(new)
        print(f"Saved to {RAW_PATH}")
