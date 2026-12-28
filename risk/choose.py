"""Check LightGBM on validation, set the risk bands and save it as the live model.

Run after stack.py (live, noexternal, plus, steps):  python risk/choose.py
Test rows are not read here. If a check fails, the script stops and no model is kept.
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

from common import (CATEGORIES, FEATURES, KEPT_ASIDE, MODELS, NUMBERS, OFFLINE, ROOT,
                    calibration_table, load_rows, middle_95, resample_scores)
from models import raw_g
from stack import fit, predict_all, probability

MIN_LEAD_L = 0.005     # LightGBM must beat logistic regression by this much ROC-AUC
EXTERNAL_LEAD = 0.02   # the external scores must add this much to stay
MAX_GAP = 2.0          # calibration, percentage points
MAX_MEMORY = 250       # MB
FILES = ["risk.json", "risk.txt"]


def measure(true, p):
    return {"roc_auc": roc_auc_score(true, p), "pr_auc": average_precision_score(true, p),
            "brier": brier_score_loss(true, p)}


def check(passed, text):
    print(f"   {'PASS' if passed else 'FAIL'}: {text}")
    return passed


def save(booster, levels, setting, bands, scores):
    """No pickle: LightGBM's own text format, plus everything else as plain JSON."""
    details = {
        "purpose": "Decision support for a human reviewer. Orders the queue, decides nothing.",
        "numbers": NUMBERS, "categories": levels, "bands": bands, "setting": setting,
        "versions": {"numpy": np.__version__, "lightgbm": lgb.__version__},
        "date": date.today().isoformat(), "validation": scores,
    }
    (MODELS / "risk.json").write_text(json.dumps(details, indent=1) + "\n", encoding="utf-8", newline="\n")
    (MODELS / "risk.txt").write_text(booster.model_to_string(), encoding="utf-8", newline="\n")


def fresh_process():
    """Load the model and score one customer in a new Python where only numpy and
    lightgbm (with scipy, which lightgbm needs) can be imported. Returns peak MB."""
    code = """
import sys
sys.path.insert(0, "risk")
for name in ["pandas", "sklearn", "catboost", "matplotlib", "joblib", "duckdb"]:
    sys.modules[name] = None  # importing any of these would now fail
import explain
explain.RiskModel(version=1).explain(explain.MADE_UP)
import psutil
m = psutil.Process().memory_info()
print(getattr(m, "peak_wset", m.rss) / 1e6)
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    return float(done.stdout)


def main():
    rows = load_rows("validation")
    true = rows["TARGET"].to_numpy()
    train = load_rows("train")
    fitted = {v: joblib.load(OFFLINE / f"{v}.joblib") for v in ["live", "noexternal", "plus"]}
    live = fitted["live"]
    booster, levels = live["models"]["G"]
    assert booster.feature_name() == FEATURES and list(levels) == CATEGORIES
    assert not {*KEPT_ASIDE, "TARGET", "is_male", "age"} & set(FEATURES)

    print("1. MODELS (validation)")
    p = {"Baseline": np.full(len(rows), train["TARGET"].mean()), **predict_all(live, rows)}
    for name, (model, features) in joblib.load(OFFLINE / "steps.joblib").items():
        p[name] = probability(raw_g(model, rows, features))
    p["G without external scores"] = predict_all(fitted["noexternal"], rows)["G"]
    p["G plus gender and age (offline)"] = predict_all(fitted["plus"], rows)["G"]
    table = pd.DataFrame({name: measure(true, value) for name, value in p.items()}).T
    print(table.round(4).to_string())
    print(f"   PR-AUC of random guessing = default rate = {true.mean():.4f}")

    print("\n2. CHECKS FOR LIGHTGBM (G)")
    draws = resample_scores(true, {n: p[n] for n in "LGS"}, roc_auc_score)
    lead = table.loc["G", "roc_auc"] - table.loc["L", "roc_auc"]
    low, high = middle_95(draws["G"] - draws["L"])
    stack_low, stack_high = middle_95(draws["S"] - draws["G"])
    print(f"   G minus L: {lead:+.5f} (95% range {low:+.5f} to {high:+.5f})")
    print(f"   stack minus G: {table.loc['S', 'roc_auc'] - table.loc['G', 'roc_auc']:+.5f}"
          f" (95% range {stack_low:+.5f} to {stack_high:+.5f}): this is why the stack is not live")
    calibration = calibration_table(true, p["G"])
    print(calibration.round(2).to_string())
    worst = calibration["gap"].abs().max()
    external = table.loc["G", "roc_auc"] - table.loc["G without external scores", "roc_auc"]
    ok = [
        check(lead >= MIN_LEAD_L and low > 0, f"beats L by {MIN_LEAD_L} or more, range above 0"),
        check(external >= EXTERNAL_LEAD, f"external scores add {external:+.4f} (needs {EXTERNAL_LEAD:+.2f})"),
        check(worst <= MAX_GAP, f"largest calibration gap {worst:.2f} points (limit {MAX_GAP})"),
    ]
    # Train again from the start: the same data and seed must give the very same model.
    again, _ = fit("G", train, FEATURES, live["settings"]["G"])
    ok.append(check(again.model_to_string() == booster.model_to_string(), "a second training gives an identical model"))
    if not all(ok):
        raise SystemExit("A check failed. Nothing saved: tell the owner and PLAN.")

    print("\n3. RISK BANDS (validation)")
    low_below, high_from = (float(q) for q in np.quantile(p["G"], [0.50, 0.80]))
    print(f"   Low: below {low_below:.4f}   High: from {high_from:.4f}")
    bands = {"Low": p["G"] < low_below, "Medium": (p["G"] >= low_below) & (p["G"] < high_from), "High": p["G"] >= high_from}
    for name, inside in bands.items():
        print(f"   {name:<7}{inside.sum():>7,} people   real default rate {true[inside].mean():.2%}")

    save(booster, levels, live["settings"]["G"], {"low_below": low_below, "high_from": high_from},
         {k: round(v, 4) for k, v in table.loc["G"].items()})

    print("\n4. SAVED FILES")
    from explain import RiskModel  # reads the files just written, with its own code

    saved = RiskModel(version=1)
    customers = rows[FEATURES].to_dict("records")
    inputs = saved.inputs(customers)
    difference = np.abs(probability(saved.raw_scores(inputs)) - p["G"]).max()
    sums = np.abs(saved.contributions(inputs).sum(axis=1) - saved.raw_scores(inputs)).max()
    explained = [saved.explain(c) for c in customers[:2000]]  # raises an error if one fails
    memory = fresh_process()
    ok = [
        check(difference < 1e-6, f"same probabilities on all {len(rows):,} rows (largest difference {difference:.1e})"),
        check(sums < 1e-6, f"contributions add up to the raw score (largest difference {sums:.1e})"),
        check(all(e["raises"] or e["lowers"] for e in explained), f"reasons work for {len(explained):,} customers"),
        check(memory <= MAX_MEMORY, f"works with only numpy and lightgbm, peak memory {memory:.0f} MB (limit {MAX_MEMORY})"),
    ]
    for file in FILES:
        print(f"   models/{file}: {(MODELS / file).stat().st_size / 1e6:.2f} MB")
    if not all(ok):
        for file in FILES:
            (MODELS / file).unlink()
        raise SystemExit("A check failed. The model files were removed: tell the owner and PLAN.")
    print("   All checks passed. LightGBM is the live model.")


if __name__ == "__main__":
    main()
