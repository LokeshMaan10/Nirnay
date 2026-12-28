"""Final comparison of version 1 and version 2 on unseen messages. Run once.

    python intent/evaluate_v2.py               score every new test set that exists
    python intent/evaluate_v2.py --only-blind  later: score only the human blind file
    python intent/evaluate_v2.py --dry-run     try the script on validation rows

Nothing is changed after seeing these scores. Only totals are printed, no sentences.
"""

import hashlib
import json
import sys

import joblib
import numpy as np
import pandas as pd

from evaluate import RESAMPLES, SEED, print_score
from sources import CLASSES, ROOT, TEST, normalise, read_examples, read_own
from train import macro_f1

MODELS = {"V1": "intent", "V2": "intent_v2"}
SETS = {
    "BLIND, WRITTEN BY PEOPLE (headline)": "intent_test_blind.txt",
    "WRITTEN BY AI (secondary)": "intent_test_ai_v2.txt",
}


def difference_range(true, first, second):
    """95% range of (second - first), using a paired bootstrap.

    Both models are scored on the SAME redrawn messages each time. If a redraw
    happens to be easy, it is easy for both, so that luck cancels out.
    """
    true, first, second = np.asarray(true), np.asarray(first), np.asarray(second)
    rng = np.random.default_rng(SEED)
    differences = []
    for _ in range(RESAMPLES):
        rows = rng.integers(0, len(true), len(true))
        differences.append(macro_f1(true[rows], second[rows]) - macro_f1(true[rows], first[rows]))
    return np.percentile(differences, [2.5, 97.5])


def compare(name, rows, models, thresholds):
    print(f"\n===== {name} =====")
    is_example = rows["text"].map(normalise).isin(read_examples())
    rows = rows[~is_example].reset_index(drop=True)
    print(f"Rows: {len(rows)} (example sentences dropped: {is_example.sum()})")
    true = rows["label"]

    predictions = {}
    for version, model in models.items():
        predicted = pd.Series(model.predict(rows["text"]))
        confidence = model.predict_proba(rows["text"]).max(axis=1)
        predictions[version] = predicted
        print()
        print_score(version, true, predicted)
        table = pd.crosstab(true, predicted, rownames=["true"], colnames=["predicted"])
        print(table.reindex(index=CLASSES, columns=CLASSES, fill_value=0))
        action = predicted != "other"
        accepted = action & (confidence >= thresholds[version])
        requests = true != "other"
        print(f"   threshold {thresholds[version]:.2f}: {accepted.sum()} of {action.sum()} action "
              f"predictions accepted, {(accepted & (true == predicted)).sum()} of them correct")
        print(f"   requests missed as 'other': {(requests & ~action).sum()} of {requests.sum()}")

    difference = macro_f1(true, predictions["V2"]) - macro_f1(true, predictions["V1"])
    low, high = difference_range(true, predictions["V1"], predictions["V2"])
    print(f"\nV2 minus V1: {difference:+.3f} (95% range {low:+.3f} to {high:+.3f})")


def main():
    models, thresholds = {}, {}
    for version, file in MODELS.items():
        path = ROOT / f"models/{file}.joblib"
        models[version] = joblib.load(path)
        details = json.loads((ROOT / f"models/{file}.json").read_text(encoding="utf-8"))
        thresholds[version] = details["threshold"]
        # The fingerprint proves later which model file was scored.
        print(version, hashlib.sha256(path.read_bytes()).hexdigest()[:16], "threshold", thresholds[version])

    if "--dry-run" in sys.argv:
        data = pd.read_csv(ROOT / "data/processed/intent_v2.csv")
        for split in ["validation", "human_validation"]:
            compare(f"DRY RUN: {split}, not a test score", data[data["split"] == split], models, thresholds)
        return

    for name, file in SETS.items():
        if "--only-blind" in sys.argv and file != "intent_test_blind.txt":
            continue
        if not (TEST / file).exists():
            print(f"\n{name}: skipped, {file} does not exist")
            continue
        compare(name, read_own(TEST / file), models, thresholds)


if __name__ == "__main__":
    main()
