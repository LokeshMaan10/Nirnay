"""Try settings for one model with 3-fold cross-validation, on train rows only.

    python risk/tune.py L      (also G, C)

Cross-validation: cut the train rows into 3 parts. Three times, train on two parts
and score the third. The average is a fairer score than one single cut.
Every try is saved to risk/tuning/<model>.json. Validation rows are never read here.
"""

import json
import sys
import time

import numpy as np
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold

from common import FEATURES, FOLDS, ROOT, load_rows
from models import FIT, RAW, SEED

RESULTS = ROOT / "risk/tuning"


def log_uniform(rng, low, high):
    """A random number where 0.01 to 0.1 is as likely as 0.1 to 1."""
    return float(np.exp(rng.uniform(np.log(low), np.log(high))))


def settings_to_try(name):
    rng = np.random.default_rng(SEED)
    if name == "L":
        return [{"C": float(c)} for c in np.logspace(-3, 1, 6)]
    if name == "G":
        return [{
            "num_leaves": int(rng.choice([7, 15, 31, 63])),
            "learning_rate": log_uniform(rng, 0.02, 0.1),
            "min_child_samples": int(rng.choice([20, 50, 100, 200, 500])),
            "bagging_fraction": float(rng.uniform(0.6, 1.0)),
            "feature_fraction": float(rng.uniform(0.4, 1.0)),
            "lambda_l1": log_uniform(rng, 0.001, 10),
            "lambda_l2": log_uniform(rng, 0.001, 30),
        } for _ in range(30)]
    return [{
        "depth": int(rng.integers(4, 9)),  # 4 to 8
        "learning_rate": log_uniform(rng, 0.04, 0.15),
        "l2_leaf_reg": log_uniform(rng, 1, 30),
        "random_strength": float(rng.uniform(0, 3)),
    } for _ in range(12)]


def try_setting(name, setting, rows, folds):
    scores, trees = [], []
    for inside, outside in folds:
        learn, check = rows.iloc[inside], rows.iloc[outside]
        if name == "L":
            model = FIT["L"](learn, FEATURES, setting)
        else:  # the number of trees is found by early stopping inside the fold
            model = FIT[name](learn, FEATURES, setting, check=check)
            trees.append(model[0].best_iteration if name == "G" else model.tree_count_)
        scores.append(roc_auc_score(check["TARGET"], RAW[name](model, check, FEATURES)))
    return scores, trees


def main():
    name = sys.argv[1]
    rows = load_rows("train")
    folds = list(StratifiedKFold(FOLDS, shuffle=True, random_state=SEED).split(rows, rows["TARGET"]))
    RESULTS.mkdir(exist_ok=True)
    tries, started = [], time.time()
    for number, setting in enumerate(settings_to_try(name), 1):
        clock = time.time()
        scores, trees = try_setting(name, setting, rows, folds)
        if trees:
            setting["trees"] = round(float(np.mean(trees)))
        tries.append({"try": number, "setting": setting, "roc_auc": float(np.mean(scores)),
                      "folds": scores, "fold_trees": trees, "seconds": round(time.time() - clock, 1)})
        # Saved after every try, so a crash loses nothing.
        best = max(tries, key=lambda t: t["roc_auc"])
        out = {"model": name, "features": len(FEATURES), "best": best["setting"],
               "best_roc_auc": best["roc_auc"], "minutes": round((time.time() - started) / 60, 1), "tries": tries}
        (RESULTS / f"{name}.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
        short = {k: round(v, 4) for k, v in setting.items()}
        print(f"{name} {number:>2}  ROC-AUC {np.mean(scores):.5f}  {tries[-1]['seconds']:>6}s  {short}", flush=True)
    print(f"Best {name}: try {best['try']}, ROC-AUC {best['roc_auc']:.5f}, {out['minutes']} minutes")


if __name__ == "__main__":
    main()
