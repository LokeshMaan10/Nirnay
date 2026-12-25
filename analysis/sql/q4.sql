-- Q4: Do people with any overdue amount in bureau default more?
WITH overdue AS (
    -- One row per person: 1 if at least one loan has an overdue amount, else 0.
    SELECT
        SK_ID_CURR,
        MAX(CASE WHEN AMT_CREDIT_SUM_OVERDUE > 0 THEN 1 ELSE 0 END) AS has_overdue
    FROM bureau
    GROUP BY SK_ID_CURR
)
SELECT
    CASE
        WHEN overdue.has_overdue IS NULL THEN 'no bureau record'
        WHEN overdue.has_overdue = 1     THEN 'some amount overdue'
        ELSE 'nothing overdue'
    END                              AS bureau_status,
    COUNT(*)                         AS applicants,
    SUM(app.TARGET)::INTEGER         AS defaults,
    ROUND(100.0 * AVG(app.TARGET), 2) AS default_rate_pct
FROM app
LEFT JOIN overdue ON overdue.SK_ID_CURR = app.SK_ID_CURR
GROUP BY bureau_status
ORDER BY bureau_status;
