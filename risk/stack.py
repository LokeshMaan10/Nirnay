"""Train the three models with their tuned settings and combine them by stacking.

The stack did not beat LightGBM alone, so only LightGBM goes live. The stack and the
other two models stay here as offline comparisons.

    python risk/stack.py live         all live features (its LightGBM is the live model)
    python risk/stack.py noexternal   the same without the external scores
    python risk/stack.py plus         live features + gender + age, OFFLINE ONLY
    python risk/stack.py steps        LightGBM only, to split the gain into features and tuning

Only train rows are read here. Results go to data/processed/risk_offline/ (not in git).
"""

import json
import sys

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold

from common import EXTERNAL, FEATURES, FOLDS, OFFLINE, OLD_FEATURES, ROOT, load_rows
from models import FIT, RAW, SEED

VARIANTS = {
    "live": FEATURES,
    "noexternal": [f for f in FEATURES if f not in EXTERNAL],
    "plus": [*FEATURES, "is_male", "age"],
}
# LightGBM's best setting in the first attempt, on the 18 old features.
FIRST_SETTING = {"num_leaves": 15, "learning_rate": 0.03, "min_child_samples": 200, "trees": 531}
THREADS = 8  # half of this laptop's 16


def fit(name, rows, features, setting):
    return FIT[name](rows, features, setting, **({} if name == "L" else {"threads": THREADS}))


def fit_stack(scores, true):
    """Learn how much to trust each model. scores: {model name: raw scores}."""
    names = list(scores)
    while True:
        table = np.column_stack([scores[n] for n in names])
        # C=inf switches off the penalty: with three columns and 215,257 rows it isn't needed.
        model = LogisticRegression(C=np.inf, max_iter=1000).fit(table, true)
        weights = dict(zip(names, model.coef_[0].tolist()))
        print("   weights:", {n: round(w, 4) for n, w in weights.items()}, f"start {model.intercept_[0]:.4f}")
        worst = min(weights, key=weights.get)
        if weights[worst] >= 0:
            return {"weights": weights, "start": float(model.intercept_[0])}
        # A negative weight could show a fact that raises the risk as lowering it.
        print(f"   {worst} has a negative weight: dropped, fitted again")
        names.remove(worst)


def raw_stack(stack, raw):
    return stack["start"] + sum(w * raw[n] for n, w in stack["weights"].items())


def probability(raw):
    return 1 / (1 + np.exp(-raw))


def predict_all(fitted, rows):
    """Probabilities of the three models, their stack (S) and a plain average (E)."""
    raw = {n: RAW[n](model, rows, fitted["features"]) for n, model in fitted["models"].items()}
    raw["S"] = raw_stack(fitted["stack"], raw)
    raw["E"] = (raw["G"] + raw["C"]) / 2
    return {n: probability(r) for n, r in raw.items()}


def main():
    variant = sys.argv[1]
    settings = {n: json.loads((ROOT / f"risk/tuning/{n}.json").read_text())["best"] for n in FIT}
    rows = load_rows("train")
    OFFLINE.mkdir(parents=True, exist_ok=True)

    if variant == "steps":
        steps = {
            "G old features, new setting": (OLD_FEATURES, settings["G"]),
            "G new features, old setting": (FEATURES, FIRST_SETTING),
        }
        fitted = {name: (fit("G", rows, f, s), f) for name, (f, s) in steps.items()}
        joblib.dump(fitted, OFFLINE / "steps.joblib")
        print("Saved steps.joblib")
        return

    features = VARIANTS[variant]
    # Out-of-fold scores: every train row is scored by a model that never saw it.
    # A model looks too good on rows it learned from, and the stack would over-trust it.
    # The same three parts as in tuning; the number of trees is already fixed.
    folds = StratifiedKFold(FOLDS, shuffle=True, random_state=SEED).split(rows, rows["TARGET"])
    unseen = {n: np.zeros(len(rows)) for n in FIT}
    for inside, outside in folds:
        learn, score = rows.iloc[inside], rows.iloc[outside]
        for n in FIT:
            unseen[n][outside] = RAW[n](fit(n, learn, features, settings[n]), score, features)

    print(f"{variant}: {len(features)} features")
    print("   correlation of out-of-fold raw scores:")
    print(np.corrcoef([unseen[n] for n in FIT]).round(4), list(FIT))
    stack = fit_stack(unseen, rows["TARGET"])

    # The final three models learn from all train rows.
    models = {n: fit(n, rows, features, settings[n]) for n in FIT}
    joblib.dump({"features": features, "settings": settings, "models": models, "stack": stack},
                OFFLINE / f"{variant}.joblib")
    print(f"Saved {variant}.joblib")


if __name__ == "__main__":
    main()
