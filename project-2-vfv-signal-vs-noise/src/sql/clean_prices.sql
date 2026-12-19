-- Clean layer: typed, validated, one row per ticker and trading day.
-- When a date was ingested more than once, keep the most recent load.
CREATE OR REPLACE TABLE clean_prices AS
SELECT
    CAST(Date AS DATE)  AS date,
    ticker,
    Open                AS open,
    High                AS high,
    Low                 AS low,
    Close               AS close,
    "Adj Close"         AS adj_close,
    Volume              AS volume,
    ingested_at
FROM raw_prices
WHERE "Adj Close" IS NOT NULL
  AND "Adj Close" > 0
QUALIFY ROW_NUMBER() OVER (PARTITION BY ticker, CAST(Date AS DATE) ORDER BY ingested_at DESC) = 1
ORDER BY date;
