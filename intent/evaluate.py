"""Final score of the frozen intent model. Meant to be run once.

    python intent/evaluate.py             score the test sets
    python intent/evaluate.py --dry-run   try the script on validation rows instead

Nothing is changed after seeing these scores: no setting, data or threshold.
Only totals are printed, never a sentence.
"""

import hashlib
import json
import sys

import joblib
import numpy as np
import pandas as pd

from sources import CLASSES, ROOT, TEST, add_label, normalise, read_examples, read_own, read_public
from train import class_f1, keyword_rule, macro_f1

RESAMPLES = 1000
SEED = 42


def macro_f1_range(true, predicted):
    """95% range: score 1,000 random redraws of the same test set (bootstrap).

    A small test set gives a wide range, which shows how far luck could move the score.
    """
    true, predicted = np.asarray(true), np.asarray(predicted)
    rng = np.random.default_rng(SEED)
    scores = []
    for _ in range(RESAMPLES):
        # Same size as the set, drawn with repeats: some rows twice, some not at all.
        rows = rng.integers(0, len(true), len(true))
        scores.append(macro_f1(true[rows], predicted[rows]))
    return np.percentile(scores, [2.5, 97.5])


def print_score(name, true, predicted):
    low, high = macro_f1_range(true, predicted)
    print(f"{name}: macro-F1 {macro_f1(true, predicted):.3f} (95% range {low:.3f} to {high:.3f})")
    print("   F1 per class:", class_f1(true, predicted))


def report(name, rows, model, threshold):
    print(f"\n===== {name} =====")
    is_example = rows["text"].map(normalise).isin(read_examples())
    rows = rows[~is_example].reset_index(drop=True)
    print(f"Rows: {len(rows)} (example sentences dropped: {is_example.sum()})")

    true = rows["label"]
    predicted = pd.Series(model.predict(rows["text"]))
    confidence = model.predict_proba(rows["text"]).max(axis=1)
    print_score("Model", true, predicted)
    table = pd.crosstab(true, predicted, rownames=["true"], colnames=["predicted"])
    print(table.reindex(index=CLASSES, columns=CLASSES, fill_value=0))

    # Same rule as in train.py: an unsure ACTION leads to a question. "other" goes on.
    action = predicted != "other"
    asks = action & (confidence < threshold)
    right = true == predicted
    acted = action & ~asks
    print(f"With threshold {threshold:.2f}:")
    print(f"   messages accepted: {(~asks).sum()} of {len(rows)} ({(~asks).mean():.1%}), "
          f"correct among them: {right[~asks].sum()} ({right[~asks].mean():.1%})")
    print(f"   action predictions accepted: {acted.sum()} of {action.sum()}, "
          f"correct among them: {right[acted].sum()} ({right[acted].mean():.1%})")
    return rows


def main():
    model = joblib.load(ROOT / "models/intent.joblib")
    details = json.loads((ROOT / "models/intent.json").read_text(encoding="utf-8"))
    threshold = details["threshold"]
    # The fingerprint proves later that this exact model file was scored.
    fingerprint = hashlib.sha256((ROOT / "models/intent.joblib").read_bytes()).hexdigest()
    print(f"Model fingerprint {fingerprint[:16]}, threshold {threshold}")

    data = pd.read_csv(ROOT / "data/processed/intent.csv")
    biggest = data.loc[data["split"] == "train", "label"].mode()[0]

    if "--dry-run" in sys.argv:
        validation = data[data["split"] == "validation"]
        sets = {"DRY RUN: validation rows, not a test score": validation}
    else:
        sets = {"HUMAN (headline)": read_own(TEST / "intent_test_human.txt")}
        blind = TEST / "intent_test_blind.txt"
        if blind.exists():
            sets["NEW UNSEEN"] = read_own(blind)
        else:
            print("NEW UNSEEN: skipped, intent_test_blind.txt does not exist")
        sets["AI-WRITTEN"] = read_own(TEST / "intent_test_ai.txt")
        sets["PUBLIC TEST"] = pd.concat(
            [add_label(read_public(source, "test")) for source in ["banking77", "clinc150"]]
        )

    for number, (name, rows) in enumerate(sets.items()):
        rows = report(name, rows, model, threshold)
        if number == 0:  # the baselines are scored on the headline set only
            print_score("Keyword rule", rows["label"], rows["text"].map(keyword_rule))
            print_score(f"Always '{biggest}'", rows["label"], pd.Series(biggest, index=rows.index))


if __name__ == "__main__":
    main()
