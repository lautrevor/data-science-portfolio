"""Build the DuckDB database from the raw price file.

Layers:
    raw_prices    prices exactly as ingested
    clean_prices  typed, validated, one row per trading day
    features      returns, targets, lags and rolling statistics

The pipeline stops with an error if any data quality check fails.

Usage:
    python src/transform.py
"""
from datetime import date
from pathlib import Path
from typing import Dict, Optional

import duckdb

PROJECT_DIR = Path(__file__).parent.parent
RAW_PATH = PROJECT_DIR / "data" / "raw" / "vfv_prices.parquet"
DB_PATH = PROJECT_DIR / "data" / "vfv.duckdb"
SQL_DIR = Path(__file__).parent / "sql"

MAX_DAILY_MOVE = 0.25   # a larger one-day move is treated as a data error
MAX_GAP_DAYS = 5        # weekends plus a holiday are at most 4 calendar days
MAX_AGE_DAYS = 7        # latest row must be at most this old

QUALITY_CHECKS = {
    "duplicate dates": """
        SELECT COUNT(*) FROM (
            SELECT date FROM clean_prices GROUP BY date HAVING COUNT(*) > 1
        )""",
    "invalid prices": """
        SELECT COUNT(*) FROM clean_prices
        WHERE low <= 0 OR low > high
           OR open NOT BETWEEN low AND high
           OR close NOT BETWEEN low AND high""",
    "extreme daily moves": f"""
        SELECT COUNT(*) FROM (
            SELECT ABS(adj_close / LAG(adj_close) OVER (ORDER BY date) - 1) AS move
            FROM clean_prices
        ) WHERE move > {MAX_DAILY_MOVE}""",
    "gaps between trading days": f"""
        SELECT COUNT(*) FROM (
            SELECT date - LAG(date) OVER (ORDER BY date) AS gap FROM clean_prices
        ) WHERE gap > {MAX_GAP_DAYS}""",
}


def load_raw(con: duckdb.DuckDBPyConnection, raw_path: Path) -> None:
    con.execute(
        f"CREATE OR REPLACE TABLE raw_prices AS SELECT * FROM read_parquet('{raw_path.as_posix()}')"
    )


def run_sql_file(con: duckdb.DuckDBPyConnection, name: str) -> None:
    con.execute((SQL_DIR / name).read_text())


def check_quality(con: duckdb.DuckDBPyConnection, today: Optional[date] = None) -> Dict[str, int]:
    """Return failing-row counts per check; raise ValueError if any check fails."""
    results = {name: con.execute(sql).fetchone()[0] for name, sql in QUALITY_CHECKS.items()}

    latest = con.execute("SELECT MAX(date) FROM clean_prices").fetchone()[0]
    today = today or date.today()
    results["stale data"] = int(latest is None or (today - latest).days > MAX_AGE_DAYS)

    failed = [name for name, count in results.items() if count > 0]
    if failed:
        raise ValueError(f"Data quality checks failed: {failed} ({results})")
    return results


def build(raw_path: Path = RAW_PATH, db_path: Path = DB_PATH, today: Optional[date] = None) -> Dict[str, int]:
    """Rebuild every layer from the raw file and return row counts per table."""
    con = duckdb.connect(str(db_path))
    try:
        load_raw(con, raw_path)
        run_sql_file(con, "clean_prices.sql")
        check_quality(con, today=today)
        run_sql_file(con, "features.sql")
        return {
            table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ["raw_prices", "clean_prices", "features"]
        }
    finally:
        con.close()


def main() -> None:
    if not RAW_PATH.exists():
        raise SystemExit("Raw file not found: run `python src/ingest.py` first")
    counts = build()
    print("Data quality checks passed")
    for table, n in counts.items():
        print(f"{table:<13} {n:>6} rows")
    print(f"Saved to {DB_PATH}")


if __name__ == "__main__":
    main()
