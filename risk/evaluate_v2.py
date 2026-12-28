"""Final test of version 2 on 45,000 new people. Meant to be run once.

    python risk/evaluate_v2.py             score the new test people
    python risk/evaluate_v2.py --dry-run   try the script on validation rows instead

Nothing is changed after seeing these numbers. Grouped results only, no single person.
"""

import hashlib
import json
import sys

import joblib
import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from common import FEATURES, MODELS, OFFLINE, ROOT, calibration_table, load_rows, middle_95, resample_scores
from explain import RiskModel
from rebalance import load_v2
from train_v2 import FILES, fairness, gap, groups, predict, probability

SCORES = {"roc_auc": roc_auc_score, "pr_auc": average_precision_score, "brier": brier_score_loss}
RESULTS = ROOT / "risk/results/test_v2.json"
NAMES = ["G2", "G1", "L1", "L2"]


def resample_gaps(true, high, members, repeats=500, seed=42):
    """Bootstrap the age and gender gaps. high: {model: True where a person is in High}.
    Every model sees the same redraws, so their gaps can be subtracted."""
    rng = np.random.default_rng(seed)
    result = {(m, kind): np.zeros(repeats) for m in high for kind in ["age", "gender"]}
    for i in range(repeats):
        people = rng.integers(0, len(true), len(true))
        paid = true[people] == 0
        for m in high:
            in_high = high[m][people]
            for kind in ["age", "gender"]:
                shares = [in_high[paid & inside[people]].mean() for k, _, inside in members if k == kind]
                result[m, kind][i] = 100 * (max(shares) - min(shares))
    return result


def line(value, draws, digits=4):
    low, high = middle_95(draws)
    return [float(value), float(low), float(high)], f"{value:+.{digits}f} (95% range {low:+.{digits}f} to {high:+.{digits}f})"


def main():
    dry = "--dry-run" in sys.argv
    if RESULTS.exists() and not dry:
        raise SystemExit("The final test has already been run. Its results are in risk/results/test_v2.json.")
    rows = load_rows("validation") if dry else load_v2("test_v2")
    print("DRY RUN on validation rows, not a test score" if dry else "FINAL TEST of version 2")
    assert dry or len(rows) == 45_000
    for file in FILES:
        print(f"   {file}: {hashlib.sha256((MODELS / file).read_bytes()).hexdigest()[:16]}")

    true = rows["TARGET"].to_numpy()
    offline = joblib.load(OFFLINE / "v2.joblib")
    p = predict({name: offline["models"][name] for name in NAMES}, rows)
    saved = RiskModel(version=2)  # G2 is scored from the saved files, as the app would do it
    p["G2"] = probability(saved.raw_scores(saved.inputs(rows[FEATURES].to_dict("records"))))
    cut = offline["high_from"]  # each model's own cut-off, set on validation
    high = {name: p[name] >= cut[name] for name in NAMES}
    members = groups(rows)
    out = {"people": len(rows), "default_rate": float(true.mean())}
    print(f"\nPeople: {len(rows):,}, defaults: {true.sum():,}, default rate {true.mean():.4f} (= PR-AUC of guessing)", flush=True)

    print("\n1. SCORES with 95% ranges (bootstrap, 500 resamples)")
    draws = {s: resample_scores(true, p, score) for s, score in SCORES.items()}
    out["scores"] = {}
    for name in NAMES:
        out["scores"][name] = {s: [float(f(true, p[name])), *middle_95(draws[s][name]).tolist()] for s, f in SCORES.items()}
        print(f"   {name}  " + "   ".join(f"{s} {v:.4f} ({lo:.4f} to {hi:.4f})" for s, (v, lo, hi) in out["scores"][name].items()))
    out["caught"] = {name: 100 * float(high[name][true == 1].mean()) for name in NAMES}
    print("   share of defaults caught in High (%):", {n: round(v, 1) for n, v in out["caught"].items()})
    print("   share of people in High (%):", {n: round(100 * float(high[n].mean()), 1) for n in NAMES})

    print("\n2. PAIRED DIFFERENCES")
    out["differences"] = {}
    for other in ["G1", "L1", "L2"]:
        for s in SCORES:
            value = out["scores"]["G2"][s][0] - out["scores"][other][s][0]
            out["differences"][f"G2 minus {other}, {s}"], text = line(value, draws[s]["G2"] - draws[s][other])
            print(f"   G2 minus {other}, {s}: {text}")

    print("\n3. ARE THE PROBABILITIES RIGHT? (G2, 10 equal groups)")
    calibration = calibration_table(true, p["G2"])
    out["calibration"] = calibration.reset_index().astype(float).to_dict("list")
    print(calibration.round(2).to_string())
    print(f"   largest gap: {calibration['gap'].abs().max():.2f} points")

    print("\n4. RISK BANDS (G2, cut-offs set on validation)")
    band = np.array([saved.band(x) for x in p["G2"]])
    out["bands"] = {}
    for name in ["Low", "Medium", "High"]:
        inside = band == name
        out["bands"][name] = {"people": int(inside.sum()), "real_default_pct": 100 * float(true[inside].mean())}
        print(f"   {name:<7}{inside.sum():>7,} people ({inside.mean():.1%})   real default rate {true[inside].mean():.2%}")

    print("\n5. AGE AND GENDER (never features; percentages)")
    out["fairness"], out["gaps"] = {}, {}
    tables = {name: fairness(members, true, p[name], cut[name]) for name in NAMES}
    for name in ["G1", "G2"]:
        out["fairness"][name] = tables[name].to_dict("list")
        print(f"   {name}:")
        print(tables[name].round(3).to_string(index=False))
    gap_draws = resample_gaps(true, high, members)
    for kind in ["age", "gender"]:
        for name in NAMES:
            out["gaps"][f"{name}, {kind}"], text = line(gap(tables[name], kind), gap_draws[name, kind], 1)
            print(f"   {kind} gap {name}: {text}")
        value = gap(tables["G2"], kind) - gap(tables["G1"], kind)
        out["gaps"][f"G2 minus G1, {kind}"], text = line(value, gap_draws["G2", kind] - gap_draws["G1", kind], 1)
        print(f"   {kind} gap G2 minus G1: {text}")

    if not dry:
        RESULTS.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
        print("\nSaved risk/results/test_v2.json (grouped numbers for the notebook)")


if __name__ == "__main__":
    main()
