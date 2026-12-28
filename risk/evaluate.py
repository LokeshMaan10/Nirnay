"""Final test of the frozen risk models. Meant to be run once.

    python risk/evaluate.py             score the 45,927 test rows
    python risk/evaluate.py --dry-run   try the script on validation rows instead

Nothing is changed after seeing these numbers. Grouped results only, no single person.
Results are also saved for the notebook in risk/results/.
"""

import hashlib
import json
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, precision_recall_curve, roc_auc_score, roc_curve

from choose import FILES, measure
from common import FEATURES, MODELS, OFFLINE, ROOT, calibration_table, load_rows, middle_95, resample_scores
from explain import FACT_OF, RiskModel
from stack import predict_all, probability

SCORES = {"roc_auc": roc_auc_score, "pr_auc": average_precision_score, "brier": brier_score_loss}


def fairness(rows, p, high_from):
    """Each group: is the score as good, as accurate, and as fair to people who paid?"""
    age = -rows["DAYS_BIRTH"] / 365.25
    groups = {"gender": rows["CODE_GENDER"].where(rows["CODE_GENDER"].isin(["F", "M"])),
              "age": pd.cut(age, [20, 30, 40, 50, 60, 200], right=False,
                            labels=["20-29", "30-39", "40-49", "50-59", "60+"])}
    result = []
    for kind, group in groups.items():
        for name in sorted(group.dropna().unique()):
            inside = (group == name).to_numpy()
            true, score = rows["TARGET"].to_numpy()[inside], p[inside]
            result.append({
                "kind": kind, "group": name, "people": int(inside.sum()),
                "real_default_pct": 100 * true.mean(), "average_prediction_pct": 100 * score.mean(),
                "roc_auc": roc_auc_score(true, score),
                # People who paid back, but whom the reviewer would see as High.
                "paid_but_high_pct": 100 * (score[true == 0] >= high_from).mean(),
            })
        print(f"   people in no {kind} group: {group.isna().sum()}")
    return pd.DataFrame(result)


def curve_points(true, p):
    """About 200 points per curve: enough to draw, and no single person can be seen."""
    pick = np.linspace(0, 1, 201)
    x, y, _ = roc_curve(true, p)
    precision, recall, _ = precision_recall_curve(true, p)
    return {"grid": pick.tolist(), "true_positive": np.interp(pick, x, y).tolist(),
            "precision": np.interp(pick, recall[::-1], precision[::-1]).tolist()}


def main():
    dry = "--dry-run" in sys.argv
    saved_results = ROOT / "risk/results/test.json"
    if saved_results.exists() and not dry:
        raise SystemExit("The final test has already been run. Its results are in risk/results/test.json.")
    rows = load_rows("validation" if dry else "test")
    print("DRY RUN on validation rows, not a test score" if dry else "FINAL TEST")
    true = rows["TARGET"].to_numpy()
    assert dry or len(rows) == 45_927
    for file in FILES:
        print(f"   {file}: {hashlib.sha256((MODELS / file).read_bytes()).hexdigest()[:16]}")

    # G is scored from the saved files, exactly as the app will do it.
    saved = RiskModel(version=1)
    p = {"Baseline": np.full(len(rows), load_rows("train")["TARGET"].mean())}
    p.update(predict_all(joblib.load(OFFLINE / "live.joblib"), rows))
    p["G"] = probability(saved.raw_scores(saved.inputs(rows[FEATURES].to_dict("records"))))
    p["G-plus"] = predict_all(joblib.load(OFFLINE / "plus.joblib"), rows)["G"]
    print(f"\nPeople: {len(rows):,}, defaults: {true.sum():,}, default rate {true.mean():.4f} (= PR-AUC of guessing)")

    print("\n1. SCORES with 95% ranges (bootstrap, 500 resamples)")
    draws = {name: resample_scores(true, p, score) for name, score in SCORES.items()}
    table = {}
    for name in p:
        values = measure(true, p[name])
        table[name] = {s: [values[s], *middle_95(draws[s][name]).tolist()] for s in SCORES}
        print(f"   {name:<9}" + "   ".join(f"{s} {v:.4f} ({lo:.4f} to {hi:.4f})" for s, (v, lo, hi) in table[name].items()))

    print("\n2. PAIRED DIFFERENCES")
    differences = {}
    for first, second in [("G", "L"), ("S", "G")]:
        for s in SCORES:
            low, high = middle_95(draws[s][first] - draws[s][second])
            value = table[first][s][0] - table[second][s][0]
            differences[f"{first} minus {second}, {s}"] = [value, low, high]
            print(f"   {first} minus {second}, {s}: {value:+.5f} (95% range {low:+.5f} to {high:+.5f})")

    print("\n3. ARE THE PROBABILITIES RIGHT? (G, 10 equal groups)")
    calibration = calibration_table(true, p["G"])
    print(calibration.round(2).to_string())
    print(f"   largest gap: {calibration['gap'].abs().max():.2f} points")

    print("\n4. RISK BANDS (cut-offs set on validation)")
    band = pd.Series([saved.band(x) for x in p["G"]])
    bands = {}
    for name in ["Low", "Medium", "High"]:
        inside = (band == name).to_numpy()
        bands[name] = {"people": int(inside.sum()), "real_default_pct": 100 * true[inside].mean()}
        print(f"   {name:<7}{inside.sum():>7,} people ({inside.mean():.1%})   real default rate {true[inside].mean():.2%}")

    print("\n5. FAIRNESS (G; gender and age are not features)")
    fair = fairness(rows, p["G"], saved.details["bands"]["high_from"])
    print(fair.round(3).to_string(index=False))
    for kind, part in fair.groupby("kind"):
        gap = part["paid_but_high_pct"].max() - part["paid_but_high_pct"].min()
        print(f"   {kind}: 'paid but High' differs by {gap:.1f} points, ROC-AUC by {part['roc_auc'].max() - part['roc_auc'].min():.3f}")

    if not dry:
        # Average size of each fact's contribution, over all train rows.
        parts = saved.contributions(saved.inputs(load_rows("train")[FEATURES].to_dict("records")))[:, :-1]
        facts = {}
        for column, feature in enumerate(saved.features):
            facts[FACT_OF[feature]] = facts.get(FACT_OF[feature], 0) + parts[:, column]
        size = {fact: float(np.abs(values).mean()) for fact, values in facts.items()}
        out = {"scores": table, "differences": differences, "calibration": calibration.reset_index().astype(float).to_dict("list"),
               "bands": bands, "fairness": fair.to_dict("list"), "contribution_size": size,
               "curves": {n: curve_points(true, p[n]) for n in ["L", "G"]}, "default_rate": float(true.mean())}
        saved_results.parent.mkdir(exist_ok=True)
        saved_results.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
        print("\nSaved risk/results/test.json (grouped numbers for the notebook)")


if __name__ == "__main__":
    main()
