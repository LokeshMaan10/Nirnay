-- Q5: How does the default rate change with the share of a person's previous
--     applications that were refused?
WITH history AS (
    -- One row per person: refused applications divided by all applications.
    SELECT
        SK_ID_CURR,
        AVG(CASE WHEN NAME_CONTRACT_STATUS = 'Refused' THEN 1.0 ELSE 0.0 END) AS refused_share
    FROM previous_application
    GROUP BY SK_ID_CURR
),
labelled AS (
    SELECT
        app.TARGET,
        CASE
            WHEN history.refused_share IS NULL  THEN 'no previous application'
            WHEN history.refused_share = 0      THEN '0% refused'
            WHEN history.refused_share <= 0.25  THEN 'up to 25% refused'
            WHEN history.refused_share <= 0.50  THEN 'over 25% to 50% refused'
            ELSE 'over 50% refused'
        END AS refused_group,
        history.refused_share
    FROM app
    LEFT JOIN history ON history.SK_ID_CURR = app.SK_ID_CURR
)
SELECT
    refused_group,
    COUNT(*)                         AS applicants,
    SUM(TARGET)::INTEGER             AS defaults,
    ROUND(100.0 * AVG(TARGET), 2)    AS default_rate_pct
FROM labelled
GROUP BY refused_group
ORDER BY MIN(refused_share) NULLS FIRST;               -- lowest share first
