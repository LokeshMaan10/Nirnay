-- Q1: How does the default rate differ by income type?
SELECT
    NAME_INCOME_TYPE                 AS income_type,
    COUNT(*)                         AS applicants,
    SUM(TARGET)::INTEGER             AS defaults,      -- TARGET is 1 or 0, so the sum counts defaults
    ROUND(100.0 * AVG(TARGET), 2)    AS default_rate_pct
FROM app
GROUP BY NAME_INCOME_TYPE
ORDER BY applicants DESC;
