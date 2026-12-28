"""Build one row of features per applicant, and set aside 200 demo customers.

Run after analysis/load_data.py:  python risk/features.py

Features describe the customer, not the loan they asked for, because a request for
a higher card limit has no loan amount or goods price.
"""

import duckdb
import pandas as pd
from sklearn.model_selection import train_test_split

from common import CATEGORIES, DATABASE, FEATURES, KEPT_ASIDE, NUMBERS, PROCESSED, TABLE

SEED = 42
DEMO_CUSTOMERS = 200

SQL = """
WITH bureau_person AS (
    -- One row per person BEFORE joining, so nobody is counted twice.
    -- FILTER keeps only the rows that a single number should look at.
    SELECT
        SK_ID_CURR,
        COUNT(*)                                          AS bureau_loans,
        COUNT(*) FILTER (WHERE CREDIT_ACTIVE = 'Active')  AS bureau_active_loans,
        AVG(CASE WHEN CREDIT_ACTIVE = 'Closed' THEN 1 ELSE 0 END)   AS closed_share,
        MAX(CASE WHEN AMT_CREDIT_SUM_OVERDUE > 0 THEN 1 ELSE 0 END) AS bureau_any_overdue,
        MAX(AMT_CREDIT_MAX_OVERDUE) FILTER (WHERE main_currency)    AS highest_past_overdue,
        SUM(CNT_CREDIT_PROLONG)                           AS times_prolonged,
        COUNT(DISTINCT CREDIT_TYPE)                       AS loan_types,
        -- DAYS_CREDIT is negative (days before the application): MAX is the newest loan.
        -MAX(DAYS_CREDIT) / 365.25                        AS years_since_newest_loan,
        -MIN(DAYS_CREDIT) / 365.25                        AS years_since_oldest_loan,
        COUNT(*) FILTER (WHERE DAYS_CREDIT >= -365)       AS loans_last_year,
        -- Amounts in the main currency only. Other currencies can't be added to it.
        SUM(AMT_CREDIT_SUM_DEBT) FILTER (WHERE main_currency) AS total_debt,
        SUM(AMT_CREDIT_SUM) FILTER (WHERE main_currency)      AS total_credit,
        -- For a ratio, use only the loans where both amounts are known.
        SUM(AMT_CREDIT_SUM_DEBT) FILTER (WHERE main_currency AND AMT_CREDIT_SUM > 0)
            / SUM(AMT_CREDIT_SUM) FILTER (WHERE main_currency AND AMT_CREDIT_SUM > 0
                                          AND AMT_CREDIT_SUM_DEBT IS NOT NULL) AS debt_to_credit,
        COUNT(*) FILTER (WHERE is_card)                              AS cards,
        COUNT(*) FILTER (WHERE is_card AND CREDIT_ACTIVE = 'Active') AS active_cards,
        SUM(AMT_CREDIT_SUM_DEBT) FILTER (WHERE is_card AND main_currency AND AMT_CREDIT_SUM_LIMIT > 0)
            / SUM(AMT_CREDIT_SUM_LIMIT) FILTER (WHERE is_card AND main_currency
                AND AMT_CREDIT_SUM_LIMIT > 0 AND AMT_CREDIT_SUM_DEBT IS NOT NULL) AS card_debt_to_limit
    FROM (
        SELECT *, CREDIT_CURRENCY = 'currency 1' AS main_currency, CREDIT_TYPE = 'Credit card' AS is_card
        FROM bureau
    )
    GROUP BY SK_ID_CURR
),
earlier AS (
    SELECT
        *,
        NAME_CONTRACT_STATUS = 'Refused' AS refused,
        -- 1 = newest. SK_ID_PREV breaks ties, so every run gives the same answer.
        ROW_NUMBER() OVER (
            PARTITION BY SK_ID_CURR ORDER BY DAYS_DECISION DESC, SK_ID_PREV DESC
        ) AS newest_rank
    FROM previous_application
),
earlier_person AS (
    SELECT
        SK_ID_CURR,
        COUNT(*)                                          AS earlier_applications,
        AVG(refused::INTEGER)                             AS refused_share,
        AVG((NAME_CONTRACT_STATUS = 'Approved')::INTEGER) AS approved_share,
        AVG((NAME_CONTRACT_STATUS = 'Canceled')::INTEGER) AS cancelled_share,
        COUNT(*) FILTER (WHERE DAYS_DECISION >= -365)             AS applications_last_year,
        COUNT(*) FILTER (WHERE refused AND DAYS_DECISION >= -730) AS refusals_last_2_years,
        -MAX(DAYS_DECISION) / 365.25                              AS years_since_latest_application,
        -MAX(DAYS_DECISION) FILTER (WHERE refused) / 365.25       AS years_since_latest_refusal,
        -- Only approved applications: a refused one granted nothing.
        AVG(AMT_CREDIT / AMT_APPLICATION)
            FILTER (WHERE NAME_CONTRACT_STATUS = 'Approved' AND AMT_APPLICATION > 0) AS granted_to_asked,
        COUNT(*) FILTER (WHERE NAME_CONTRACT_TYPE = 'Revolving loans')               AS card_applications,
        -- Facts about the newest application only.
        MAX(refused::INTEGER) FILTER (WHERE newest_rank = 1)      AS latest_refused,
        MAX(NAME_CONTRACT_STATUS) FILTER (WHERE newest_rank = 1)  AS latest_status,
        MAX(CODE_REJECT_REASON) FILTER (WHERE newest_rank = 1)    AS latest_reject_reason,
        MAX(NAME_YIELD_GROUP) FILTER (WHERE newest_rank = 1)      AS latest_yield_group,
        MAX(NAME_PORTFOLIO) FILTER (WHERE newest_rank = 1)        AS latest_product
    FROM earlier
    GROUP BY SK_ID_CURR
)
SELECT
    a.SK_ID_CURR, s.split, a.TARGET,
    a.CODE_GENDER, a.DAYS_BIRTH,                    -- fairness check and plus model only
    a.EXT_SOURCE_1, a.EXT_SOURCE_2, a.EXT_SOURCE_3,
    -- These summaries skip a missing score and use the ones that exist.
    LIST_AVG([a.EXT_SOURCE_1, a.EXT_SOURCE_2, a.EXT_SOURCE_3]) AS external_average,
    LEAST(a.EXT_SOURCE_1, a.EXT_SOURCE_2, a.EXT_SOURCE_3)      AS external_lowest,
    GREATEST(a.EXT_SOURCE_1, a.EXT_SOURCE_2, a.EXT_SOURCE_3)   AS external_highest,
    (a.EXT_SOURCE_1 IS NULL)::INTEGER + (a.EXT_SOURCE_2 IS NULL)::INTEGER
        + (a.EXT_SOURCE_3 IS NULL)::INTEGER                    AS external_missing,
    a.AMT_INCOME_TOTAL,
    -- 365243 is a code for "not employed", not a number of days.
    CASE WHEN a.DAYS_EMPLOYED <> 365243 THEN -a.DAYS_EMPLOYED / 365.25 END AS years_employed,
    CASE WHEN a.DAYS_EMPLOYED = 365243 THEN 1 ELSE 0 END                   AS not_employed,
    CASE WHEN b.SK_ID_CURR IS NULL THEN 0 ELSE 1 END                       AS has_bureau_record,
    b.* EXCLUDE (SK_ID_CURR),
    b.total_debt / a.AMT_INCOME_TOTAL                                      AS debt_to_income,
    CASE WHEN e.SK_ID_CURR IS NULL THEN 0 ELSE 1 END                       AS has_earlier_application,
    e.* EXCLUDE (SK_ID_CURR),
    a.AMT_REQ_CREDIT_BUREAU_YEAR
-- All three splits are built here, with the same rules. Nothing is learned from them.
FROM application_train AS a
JOIN split AS s ON s.SK_ID_CURR = a.SK_ID_CURR
LEFT JOIN bureau_person AS b ON b.SK_ID_CURR = a.SK_ID_CURR  -- LEFT keeps people with no history
LEFT JOIN earlier_person AS e ON e.SK_ID_CURR = a.SK_ID_CURR
ORDER BY a.SK_ID_CURR
"""


def pick_demo_customers(table):
    """Move 200 random test people to their own part, so they are never scored."""
    test = table[table["split"] == "test"]
    demo, _ = train_test_split(
        test, train_size=DEMO_CUSTOMERS, stratify=test["TARGET"], random_state=SEED
    )
    # The order is random, so D001 to D200 say nothing about the original ids.
    demo = demo.assign(demo_id=[f"D{n:03d}" for n in range(1, len(demo) + 1)])
    table.loc[demo.index, "split"] = "demo"
    # The file the app may use later: no original id and no TARGET.
    demo[["demo_id", *FEATURES]].to_csv(PROCESSED / "demo_customers.csv", index=False, lineterminator="\n")
    demo[["demo_id", "SK_ID_CURR"]].to_csv(PROCESSED / "demo_customer_ids.csv", index=False, lineterminator="\n")


def main():
    con = duckdb.connect(str(DATABASE), read_only=True)
    table = con.sql(SQL).df()
    con.close()

    # Checks: everyone is here once, and the split is the one from Phase 2.
    print("Split counts:", table["split"].value_counts().to_dict())
    assert len(table) == 307_511 and table["SK_ID_CURR"].is_unique
    assert table["split"].value_counts().to_dict() == {"train": 215_257, "validation": 46_127, "test": 46_127}
    assert set(table.columns) == {"SK_ID_CURR", "split", "TARGET", *KEPT_ASIDE, *FEATURES}
    print(f"Rows: {len(table):,}, one per person. Live features: {len(FEATURES)}")

    # Look at train rows only.
    train = table[table["split"] == "train"]
    summary = train[NUMBERS].astype(float).describe(percentiles=[0.01, 0.5, 0.99]).T
    summary = summary[["min", "1%", "50%", "99%", "max"]]
    summary.insert(0, "missing_pct", train[NUMBERS].isna().mean() * 100)
    print("\nTrain rows, numbers:")
    print(summary.round(3).to_string())
    print("Values equal to the code 365243:", int((train[NUMBERS] == 365243).sum().sum()))
    print("\nTrain rows, categories:")
    for name in CATEGORIES:
        print(f"{name}: missing {train[name].isna().mean():.1%},", train[name].value_counts().to_dict())

    PROCESSED.mkdir(parents=True, exist_ok=True)
    pick_demo_customers(table)
    table.to_pickle(TABLE)
    print("\nAfter taking out the demo customers:", table["split"].value_counts().to_dict())
    print("Defaults among demo customers:", int(table.loc[table["split"] == "demo", "TARGET"].sum()))


if __name__ == "__main__":
    main()
