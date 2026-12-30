"""Train the attack detector: does a message try to steer the system?

python attack/train.py       (rules: tasks/17-brief.md, written before the first run)

Everything is chosen by cross-validation on the training data. The test part of the dataset is
only used to leave out training rows that nearly equal a test row.
"""

import json
from datetime import date

import joblib
import numpy as np
import sklearn
from data import ROOT, SEED, bank_train, dataset_rows, joined, without_copies
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import FeatureUnion, Pipeline

BANK_ALARMS, DATASET_ALARMS = 0.005, 0.05  # the most false alarms that are allowed
CLOSE_ENOUGH = 0.02  # settings this close count as equal, so take the simpler one


def make_model(features, C):
    words = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
    if features == "words":
        numbers = words
    else:
        pieces = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2)
        numbers = FeatureUnion([("words", words), ("pieces", pieces)])
    classifier = LogisticRegression(C=C, class_weight="balanced", max_iter=5000)
    return Pipeline([("features", numbers), ("classifier", classifier)])


def lowest_threshold(scores, kind):
    """The lowest threshold that keeps both limits for false alarms."""
    limit = 0.0
    for name, share in (("bank", BANK_ALARMS), ("normal", DATASET_ALARMS)):
        ordered = np.sort(scores[kind == name])[::-1]
        limit = max(limit, ordered[int(share * len(ordered))])  # this one may not be flagged
    return float(np.nextafter(limit, 1))


def main():
    test = [text for text, _ in dataset_rows("test")]
    all_rows = dataset_rows("train")
    rows = without_copies(all_rows, test)
    print(f"left out, nearly equal to a test row: {len(all_rows) - len(rows)}")
    attacks = [text for text, is_attack in rows if is_attack]
    normal = [text for text, is_attack in rows if not is_attack]
    bank = bank_train()

    texts = np.array([*attacks, *joined(attacks, bank, SEED), *normal, *bank], dtype=object)
    kind = np.array(
        ["attack"] * len(attacks)
        + ["joined"] * len(attacks)
        + ["normal"] * len(normal)
        + ["bank"] * len(bank)
    )
    wanted = np.isin(kind, ["attack", "joined"])
    # An attack and its joined copy are one group, so they stay in the same fold.
    first, last = len(attacks), len(texts) - len(attacks)
    groups = np.concatenate([np.arange(first), np.arange(first), np.arange(first, last)])
    order = np.random.default_rng(SEED).permutation(groups.max() + 1)
    groups = order[groups]
    print({name: int((kind == name).sum()) for name in ("attack", "joined", "normal", "bank")})

    results = []
    for features in ("words", "words and pieces"):
        for C in (1, 10, 100):
            scores = np.zeros(len(texts))
            for train, held_out in GroupKFold(5).split(texts, groups=groups):
                model = make_model(features, C).fit(texts[train], wanted[train])
                scores[held_out] = model.predict_proba(texts[held_out])[:, 1]
            threshold = lowest_threshold(scores, kind)
            flagged = scores >= threshold
            shares = {name: float(flagged[kind == name].mean()) for name in np.unique(kind)}
            found = float(flagged[wanted].mean())
            results.append(dict(features=features, C=C, threshold=threshold, found=found, **shares))
            print({k: round(v, 4) if isinstance(v, float) else v for k, v in results[-1].items()})

    best = max(r["found"] for r in results)
    chosen = next(r for r in results if r["found"] >= best - CLOSE_ENOUGH)  # simplest first
    print("chosen:", chosen["features"], chosen["C"])
    model = make_model(chosen["features"], chosen["C"]).fit(texts, wanted)
    folder = ROOT / "models"
    joblib.dump(model, folder / "attack.joblib", compress=3)
    details = {
        "trained_on": str(date.today()),
        "scikit_learn": sklearn.__version__,
        "threshold": chosen["threshold"],
        "rows": {name: int((kind == name).sum()) for name in np.unique(kind)},
        "cross_validation": results,
        "chosen": {"features": chosen["features"], "C": chosen["C"]},
    }
    (folder / "attack.json").write_text(json.dumps(details, indent=2) + "\n", encoding="utf-8")
    print("KB:", (folder / "attack.joblib").stat().st_size // 1024)


if __name__ == "__main__":
    main()
