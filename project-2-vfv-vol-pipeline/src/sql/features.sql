-- Features layer: returns, targets, lags and rolling statistics.
-- Rolling statistics are NULL until their window is full (matches pandas).
-- Only target_return and future_vol_5 look forward; every feature uses data up to day t.
CREATE OR REPLACE TABLE features AS
WITH returns AS (
    SELECT
        date,
        adj_close,
        adj_close / LAG(adj_close) OVER (ORDER BY date) - 1 AS ret
    FROM clean_prices
)
SELECT
    date,
    adj_close,
    ret,

    -- targets
    LEAD(ret, 1) OVER w                                                          AS target_return,
    CASE WHEN COUNT(ret) OVER next5 = 5 THEN STDDEV_SAMP(ret) OVER next5 END     AS future_vol_5,

    -- lagged returns
    LAG(ret, 1)  OVER w                                                          AS return_lag_1,
    LAG(ret, 5)  OVER w                                                          AS return_lag_5,
    LAG(ret, 10) OVER w                                                          AS return_lag_10,
    ABS(ret)                                                                     AS abs_return_1,

    -- rolling means
    CASE WHEN COUNT(ret) OVER last5  = 5  THEN AVG(ret) OVER last5  END          AS rolling_mean_5,
    CASE WHEN COUNT(ret) OVER last20 = 20 THEN AVG(ret) OVER last20 END          AS rolling_mean_20,

    -- rolling volatility
    CASE WHEN COUNT(ret) OVER last5  = 5  THEN STDDEV_SAMP(ret) OVER last5  END  AS vol_5,
    CASE WHEN COUNT(ret) OVER last20 = 20 THEN STDDEV_SAMP(ret) OVER last20 END  AS vol_20,
    CASE WHEN COUNT(ret) OVER last60 = 60 THEN STDDEV_SAMP(ret) OVER last60 END  AS vol_60
FROM returns
WINDOW
    w      AS (ORDER BY date),
    last5  AS (ORDER BY date ROWS BETWEEN 4  PRECEDING AND CURRENT ROW),
    last20 AS (ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW),
    last60 AS (ORDER BY date ROWS BETWEEN 59 PRECEDING AND CURRENT ROW),
    next5  AS (ORDER BY date ROWS BETWEEN 1  FOLLOWING AND 5 FOLLOWING)
ORDER BY date;
