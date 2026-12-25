-- Q2: How does the default rate change across ten equal-sized income groups?
WITH grouped AS (
    SELECT
        TARGET,
        AMT_INCOME_TOTAL,
        -- Sort everyone by income and cut the line into 10 equal parts.
        -- Many people share the same income, so SK_ID_CURR breaks ties and
        -- keeps the groups the same on every run.
        NTILE(10) OVER (ORDER BY AMT_INCOME_TOTAL, SK_ID_CURR) AS income_group
    FROM app
)
SELECT
    income_group,                                      -- 1 = lowest income
    MEDIAN(AMT_INCOME_TOTAL)         AS median_income,
    COUNT(*)                         AS applicants,
    SUM(TARGET)::INTEGER             AS defaults,
    ROUND(100.0 * AVG(TARGET), 2)    AS default_rate_pct
FROM grouped
GROUP BY income_group
ORDER BY income_group;
