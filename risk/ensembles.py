"""Does combining models beat LightGBM alone? Validation rows only.

    python risk/ensembles.py

Offline comparison. The answer was no, so LightGBM goes live by itself.
"""

import joblib
import numpy as np
from scipy.stats import rankdata
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold

from common import FEATURES, OFFLINE, load_rows, middle_95, resample_scores
from models import SEED, raw_g
from stack import fit, predict_all, probability


def weighted_average(raw, true):
    """Learn the weights on one half of validation and score the other half, both ways."""
    table, result = np.column_stack(raw), np.zeros(len(true))
    for learn, score in StratifiedKFold(2, shuffle=True, random_state=SEED).split(table, true):
        model = LogisticRegression(C=np.inf, max_iter=1000).fit(table[learn], true[learn])
        result[score] = model.predict_proba(table[score])[:, 1]
    return result


def main():
    live = joblib.load(OFFLINE / "live.joblib")
    rows = load_rows("validation")
    true = rows["TARGET"].to_numpy()
    p = predict_all(live, rows)
    three = [p[n] for n in "LGC"]
    raw = [np.log(x / (1 - x)) for x in three]

    # The same settings five times. Only the seed changes, so only luck differs.
    train = load_rows("train")
    seeds = []
    for seed in range(SEED, SEED + 5):
        model = fit("G", train, FEATURES, {**live["settings"]["G"], "seed": seed})
        seeds.append(probability(raw_g(model, rows, FEATURES)))
    print("Five seeds of G:", [round(roc_auc_score(true, s), 4) for s in seeds])

    methods = {
        "LightGBM alone": p["G"],
        "Average of 5 LightGBMs": np.mean(seeds, axis=0),
        "Weighted average": weighted_average(raw, true),
        "5 LightGBMs + CatBoost": (np.mean(seeds, axis=0) + p["C"]) / 2,
        "Stacking": p["S"],
        "Average log-odds of G and C": p["E"],
        "Soft voting (average probability)": np.mean(three, axis=0),
        "Rank average": np.mean([rankdata(x) for x in three], axis=0),
        "Highest risk of the 3": np.max(three, axis=0),
        # Each model votes yes if it puts the person in its own top 20%. Score: 0 to 3 votes.
        "Hard voting on the High band": np.sum([x >= np.quantile(x, 0.8) for x in three], axis=0),
    }
    draws = resample_scores(true, methods, roc_auc_score, repeats=200)
    base = roc_auc_score(true, p["G"])
    print(f"\n{'Method':<36}ROC-AUC   minus LightGBM alone, 95% range")
    for name, score in methods.items():
        auc = roc_auc_score(true, score)
        low, high = middle_95(draws[name] - draws["LightGBM alone"])
        print(f"{name:<36}{auc:.5f}   {auc - base:+.5f}  ({low:+.5f} to {high:+.5f})")


if __name__ == "__main__":
    main()
