"""Shared by the risk scripts: file paths and the list of live features."""

from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATABASE = ROOT / "data/home_credit.duckdb"
PROCESSED = ROOT / "data/processed"
TABLE = PROCESSED / "risk_features.pkl"
OFFLINE = PROCESSED / "risk_offline"  # trained models for comparison; not in git
MODELS = ROOT / "models"
FOLDS = 3  # the same cross-validation parts for every model

# The 18 features of the first attempt.
OLD_FEATURES = [
    "EXT_SOURCE_1", "EXT_SOURCE_2", "EXT_SOURCE_3",
    "AMT_INCOME_TOTAL", "years_employed", "not_employed",
    "has_bureau_record", "bureau_loans", "bureau_active_loans", "bureau_any_overdue",
    "years_since_newest_loan", "debt_to_credit",
    "has_earlier_application", "earlier_applications", "refused_share", "latest_refused",
    "years_since_latest_application", "AMT_REQ_CREDIT_BUREAU_YEAR",
]
NEW_NUMBERS = [
    "external_average", "external_lowest", "external_highest", "external_missing",
    "total_debt", "total_credit", "debt_to_income",
    "highest_past_overdue", "times_prolonged", "closed_share", "loans_last_year",
    "years_since_oldest_loan", "loan_types",
    "cards", "active_cards", "card_debt_to_limit",
    "approved_share", "cancelled_share", "applications_last_year", "refusals_last_2_years",
    "years_since_latest_refusal", "granted_to_asked", "card_applications",
]
CATEGORIES = ["latest_status", "latest_reject_reason", "latest_yield_group", "latest_product"]

NUMBERS = [*OLD_FEATURES, *NEW_NUMBERS]
FEATURES = [*NUMBERS, *CATEGORIES]

EXTERNAL = [f for f in NUMBERS if f.startswith(("EXT_SOURCE", "external_"))]

# Never features of the live model. Used for the fairness check and offline G-plus only.
KEPT_ASIDE = ["CODE_GENDER", "DAYS_BIRTH"]

assert not {*KEPT_ASIDE, "TARGET", "SK_ID_CURR", "is_male", "age"} & set(FEATURES)


def load_rows(split):
    """Rows of one part only: train, validation, test or demo."""
    # Imported here so that explain.py, which the server will use, never needs pandas.
    import pandas as pd

    table = pd.read_pickle(TABLE)
    rows = table[table["split"] == split].reset_index(drop=True)
    # Two extra columns for the offline G-plus model. Other or unknown gender = missing.
    rows["is_male"] = rows["CODE_GENDER"].map({"M": 1.0, "F": 0.0})
    rows["age"] = -rows["DAYS_BIRTH"] / 365.25
    numbers = [*NUMBERS, "is_male", "age"]
    rows[numbers] = rows[numbers].astype(float)
    return rows


def calibration_table(true, probability):
    """Ten equal groups by predicted probability: average prediction against reality."""
    import pandas as pd

    group = pd.qcut(pd.Series(probability).rank(method="first"), 10, labels=range(1, 11))
    data = pd.DataFrame({"group": group, "predicted": probability, "real": list(true)})
    table = data.groupby("group", observed=True).agg(
        people=("real", "size"), predicted_pct=("predicted", "mean"), real_pct=("real", "mean")
    )
    table[["predicted_pct", "real_pct"]] *= 100
    table["gap"] = table["predicted_pct"] - table["real_pct"]
    return table


def one_model(true, probability, score, repeats, seed):
    # The same seed gives every model the same redraws of people.
    rng, results = np.random.default_rng(seed), np.zeros(repeats)
    for i in range(repeats):
        people = rng.integers(0, len(true), len(true))
        results[i] = score(true[people], probability[people])
    return results


def resample_scores(true, predictions, score, repeats=500, seed=42):
    """Bootstrap: score every model on the same random redraws of the same people.

    Returns {model: scores}. Because the redraws are shared, subtracting two models'
    scores gives a paired comparison: a lucky redraw is lucky for both.
    """
    from joblib import Parallel, delayed  # one process per model, at most half the cores

    jobs = (delayed(one_model)(np.asarray(true), p, score, repeats, seed) for p in predictions.values())
    return dict(zip(predictions, Parallel(n_jobs=8)(jobs)))


def middle_95(values):
    return np.percentile(values, [2.5, 97.5])
