"""Version 2: train with and without the weights, check five gates, save the model.

    python risk/train_v2.py

G2 LightGBM with weights (planned live model)    G1 the same without weights
L2 logistic regression with weights              L1 the same without weights
Same features and settings as version 1. No tuning. The new test people are not read here.
If a gate fails, the script stops and saves nothing.
"""

import json
import subprocess
import sys
from datetime import date

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from common import CATEGORIES, FEATURES, KEPT_ASIDE, MODELS, NUMBERS, OFFLINE, ROOT, calibration_table, load_rows
from models import fit_g, fit_l, raw_g, raw_l
from rebalance import AGE_GROUPS, age_group, gender, load_v2, weights

MAX_AGE_GAP = 20.0      # points
MAX_GENDER_GAP = 4.0    # points
MAX_AUC_LOSS = 0.010    # G2 against G1
MAX_CALIBRATION = 2.0   # points
FILES = ["risk_v2.json", "risk_v2.txt"]


def probability(raw):
    return 1 / (1 + np.exp(-raw))


def predict(fitted, rows):
    return {name: probability((raw_g if name[0] == "G" else raw_l)(model, rows, FEATURES)) for name, model in fitted.items()}


def groups(rows):
    """[(kind, name, who is in it)] for the two genders and five age groups."""
    ages, genders = age_group(rows), gender(rows)
    return [("gender", g, (genders == g).to_numpy()) for g in ["Women", "Men"]] + \
           [("age", a, (ages == a).to_numpy()) for a in AGE_GROUPS]


def fairness(members, true, p, high_from):
    result = []
    for kind, name, inside in members:
        t, score = true[inside], p[inside]
        result.append({
            "kind": kind, "group": name, "people": int(inside.sum()),
            "real_default_pct": 100 * t.mean(), "average_prediction_pct": 100 * score.mean(),
            "roc_auc": roc_auc_score(t, score),
            "paid_but_high_pct": 100 * (score[t == 0] >= high_from).mean(),
            "defaulted_and_high_pct": 100 * (score[t == 1] >= high_from).mean(),
        })
    return pd.DataFrame(result)


def gap(table, kind):
    """Largest minus smallest share of non-defaulters in High, over the groups."""
    part = table.loc[table["kind"] == kind, "paid_but_high_pct"]
    return part.max() - part.min()


def check(passed, text):
    print(f"   {'PASS' if passed else 'FAIL'}: {text}")
    return passed


def fresh_process():
    """Load version 2 and score a customer without age or gender, in a new Python where
    only numpy, lightgbm and scipy can be imported. Returns peak MB."""
    code = """
import sys
sys.path.insert(0, "risk")
for name in ["pandas", "sklearn", "catboost", "matplotlib", "joblib", "duckdb"]:
    sys.modules[name] = None  # importing any of these would now fail
import explain
assert not {"age", "is_male", "CODE_GENDER", "DAYS_BIRTH"} & set(explain.MADE_UP)
explain.RiskModel(version=2).explain(explain.MADE_UP)
import psutil
m = psutil.Process().memory_info()
print(getattr(m, "peak_wset", m.rss) / 1e6)
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    return float(done.stdout)


def main():
    assert not {*KEPT_ASIDE, "TARGET", "is_male", "age"} & set(FEATURES)
    settings = {n: json.loads((ROOT / f"risk/tuning/{n}.json").read_text())["best"] for n in "LG"}
    train, rows = load_v2("train_v2"), load_rows("validation")
    true, weight = rows["TARGET"].to_numpy(), weights(train)

    fitted = {
        "G2": fit_g(train, FEATURES, settings["G"], threads=8, weight=weight),
        "G1": fit_g(train, FEATURES, settings["G"], threads=8),
        "L1": fit_l(train, FEATURES, settings["L"]),
        "L2": fit_l(train, FEATURES, settings["L"], weight=weight),
    }
    p = predict(fitted, rows)
    # High = the riskiest 20% of validation, for each model separately.
    high_from = {name: float(np.quantile(p[name], 0.80)) for name in p}
    fair = {name: fairness(groups(rows), true, p[name], high_from[name]) for name in p}

    print(f"1. MODELS (validation, {len(rows):,} people; trained on {len(train):,})")
    table = pd.DataFrame({name: {
        "roc_auc": roc_auc_score(true, x), "pr_auc": average_precision_score(true, x), "brier": brier_score_loss(true, x),
        "age_gap": gap(fair[name], "age"), "gender_gap": gap(fair[name], "gender"),
        "defaults_in_high_pct": 100 * (x[true == 1] >= high_from[name]).mean(),
    } for name, x in p.items()}).T
    print(table.round(4).to_string())
    for name in ["G1", "G2"]:
        print(f"\n   {name}:")
        print(fair[name].round(2).to_string(index=False))

    print("\n2. GATES FOR G2")
    calibration = calibration_table(true, p["G2"])
    print(calibration.round(2).to_string())
    worst = calibration["gap"].abs().max()
    loss = table.loc["G1", "roc_auc"] - table.loc["G2", "roc_auc"]
    booster, levels = fitted["G2"]
    again, _ = fit_g(train, FEATURES, settings["G"], threads=8, weight=weight)
    ok = [
        check(table.loc["G2", "age_gap"] <= MAX_AGE_GAP, f"1. age gap {table.loc['G2', 'age_gap']:.1f} points (limit {MAX_AGE_GAP})"),
        check(table.loc["G2", "gender_gap"] <= MAX_GENDER_GAP, f"2. gender gap {table.loc['G2', 'gender_gap']:.1f} points (limit {MAX_GENDER_GAP})"),
        check(loss <= MAX_AUC_LOSS, f"3. ROC-AUC {loss:.4f} below G1 (limit {MAX_AUC_LOSS})"),
        check(worst <= MAX_CALIBRATION, f"4. largest calibration gap {worst:.2f} points (limit {MAX_CALIBRATION})"),
        check(again.model_to_string() == booster.model_to_string(), "5. a second training gives an identical model"),
    ]
    if not all(ok):
        raise SystemExit("A gate failed. Nothing saved: tell PLAN.")

    print("\n3. RISK BANDS FOR G2 (validation)")
    low_below = float(np.quantile(p["G2"], 0.50))
    print(f"   Low: below {low_below:.4f}   High: from {high_from['G2']:.4f}")
    for name, inside in {"Low": p["G2"] < low_below, "Medium": (p["G2"] >= low_below) & (p["G2"] < high_from["G2"]),
                         "High": p["G2"] >= high_from["G2"]}.items():
        print(f"   {name:<7}{inside.sum():>7,} people   real default rate {true[inside].mean():.2%}")

    details = {
        "purpose": "Decision support for a human reviewer. Orders the queue, decides nothing.",
        "version": 2, "training": "rows weighted so that age and gender groups have the same default rate",
        "numbers": NUMBERS, "categories": {c: levels[c] for c in CATEGORIES},
        "bands": {"low_below": low_below, "high_from": high_from["G2"]}, "setting": settings["G"],
        "versions": {"numpy": np.__version__, "lightgbm": lgb.__version__},
        "date": date.today().isoformat(), "validation": {k: round(float(v), 4) for k, v in table.loc["G2"].items()},
    }
    (MODELS / "risk_v2.json").write_text(json.dumps(details, indent=1) + "\n", encoding="utf-8", newline="\n")
    (MODELS / "risk_v2.txt").write_text(booster.model_to_string(), encoding="utf-8", newline="\n")
    joblib.dump({"models": fitted, "high_from": high_from}, OFFLINE / "v2.joblib")

    print("\n4. SAVED FILES")
    from explain import RiskModel  # reads the files just written, with its own code

    saved = RiskModel(version=2)
    customers = rows[FEATURES].to_dict("records")
    difference = np.abs(probability(saved.raw_scores(saved.inputs(customers))) - p["G2"]).max()
    for customer in customers[:2000]:
        saved.explain(customer)  # raises an error if the parts don't add up
    ok = [
        check(difference < 1e-6, f"same probabilities on all {len(rows):,} rows (largest difference {difference:.1e})"),
        check(True, "reasons work for 2,000 customers"),
        check(True, f"works with only numpy, lightgbm and scipy, no age or gender: peak {fresh_process():.0f} MB"),
    ]
    if not all(ok):
        for file in FILES:
            (MODELS / file).unlink()
        raise SystemExit("A check failed. The version 2 files were removed: tell PLAN.")


if __name__ == "__main__":
    main()
