-- Q3: Do people with no earlier loans in bureau default more or less than
--     those with 1-3 loans, or 4 and more?
WITH loans AS (
    -- One row per person BEFORE joining, so nobody is counted twice.
    SELECT SK_ID_CURR, COUNT(*) AS loan_count
    FROM bureau
    GROUP BY SK_ID_CURR
)
SELECT
    CASE
        WHEN loans.loan_count IS NULL THEN '0 loans'   -- not in bureau at all
        WHEN loans.loan_count <= 3    THEN '1-3 loans'
        ELSE '4+ loans'
    END                              AS earlier_loans,
    COUNT(*)                         AS applicants,
    SUM(app.TARGET)::INTEGER         AS defaults,
    ROUND(100.0 * AVG(app.TARGET), 2) AS default_rate_pct
FROM app
LEFT JOIN loans ON loans.SK_ID_CURR = app.SK_ID_CURR   -- LEFT keeps people with no loans
GROUP BY earlier_loans
ORDER BY earlier_loans;
