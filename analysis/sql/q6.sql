-- Q6: Does the status of the most recent previous application matter?
WITH ranked AS (
    SELECT
        SK_ID_CURR,
        NAME_CONTRACT_STATUS,
        -- Number each person's applications, newest first. DAYS_DECISION is
        -- negative (days before today's application), so the largest is newest.
        -- SK_ID_PREV breaks ties, so the answer is the same on every run.
        ROW_NUMBER() OVER (
            PARTITION BY SK_ID_CURR
            ORDER BY DAYS_DECISION DESC, SK_ID_PREV DESC
        ) AS newest_rank
    FROM previous_application
),
latest AS (
    SELECT SK_ID_CURR, NAME_CONTRACT_STATUS
    FROM ranked
    WHERE newest_rank = 1                              -- one row per person
)
SELECT
    COALESCE(latest.NAME_CONTRACT_STATUS, 'no previous application') AS latest_status,
    COUNT(*)                         AS applicants,
    SUM(app.TARGET)::INTEGER         AS defaults,
    ROUND(100.0 * AVG(app.TARGET), 2) AS default_rate_pct
FROM app
LEFT JOIN latest ON latest.SK_ID_CURR = app.SK_ID_CURR
GROUP BY latest_status
ORDER BY applicants DESC;
