"""Score DistilBERT and version 1 on the same test messages. Meant to be run once.

    python deep/intent_test.py --dry-run    validation rows instead of the test sets
    python deep/intent_test.py

All of these sets were used before, for version 1 or 2. This is a comparison, not a fresh test.
Only totals are printed, never a message.
"""

import json
import sys

import joblib
import numpy as np
import pandas as pd
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from intent_model import DEVICE, RESULTS, ROOT, SEEDS, WEIGHTS, predict, probabilities, read_rows

from sources import TEST, add_label, normalise, read_examples, read_own, read_public
from train import class_f1, macro_f1

FILE = RESULTS / "intent_test.json"


def with_threshold(true, predicted, confidence, threshold):
    """Like the app: an unsure action leads to a question. 'other' is never held back."""
    action = predicted != "other"
    accepted = action & (confidence >= threshold)
    wanted = true != "other"
    return {"requests": int(wanted.sum()), "recognised": int((accepted & wanted & (true == predicted)).sum()),
            "accepted_actions": int(accepted.sum()), "accepted_wrong": int((accepted & (true != predicted)).sum())}


def main():
    dry = "--dry-run" in sys.argv
    if FILE.exists() and not dry:
        raise SystemExit("Already scored: see deep/results/intent_test.json")
    if dry:
        sets = {"validation": read_rows()[1]}
    else:
        sets = {name: read_own(TEST / f"intent_test_{name}.txt") for name in ["human", "ai", "ai_v2"]}
        sets["public"] = pd.concat([add_label(read_public(s, "test")) for s in ["banking77", "clinc150"]])
    old = joblib.load(ROOT / "models/intent.joblib")
    old_threshold = json.loads((ROOT / "models/intent.json").read_text(encoding="utf-8"))["threshold"]
    seeds = json.loads((RESULTS / "intent_validation.json").read_text())["seeds"]
    out = {}
    for name, rows in sets.items():
        rows = rows[~rows["text"].map(normalise).isin(read_examples())].reset_index(drop=True)
        true = rows["label"].to_numpy(dtype=object)
        guesses = {"version 1": (old.predict(rows["text"]), old.predict_proba(rows["text"]).max(1), old_threshold)}
        for seed in SEEDS:
            folder = WEIGHTS / f"intent_seed{seed}"
            model = AutoModelForSequenceClassification.from_pretrained(folder).to(DEVICE)
            p = probabilities(model, AutoTokenizer.from_pretrained(folder), rows["text"])
            guesses[f"distilbert {seed}"] = (predict(p), p.max(1), seeds[str(seed)]["threshold"])
        out[name] = {"rows": len(rows), "models": {}}
        rng = np.random.default_rng(42)
        draws = [rng.integers(0, len(rows), len(rows)) for _ in range(1000)]
        scores = {}
        for m, (predicted, confidence, threshold) in guesses.items():
            predicted = np.asarray(predicted, dtype=object)
            scores[m] = np.array([macro_f1(true[d], predicted[d]) for d in draws])
            out[name]["models"][m] = {
                "macro_f1": macro_f1(true, predicted), "range": np.percentile(scores[m], [2.5, 97.5]).tolist(),
                "class_f1": class_f1(true, predicted), "threshold": threshold,
                "with_threshold": None if threshold is None else with_threshold(true, predicted, confidence, threshold)}
        lead = scores["distilbert 42"] - scores["version 1"]
        out[name]["distilbert_minus_version_1"] = [
            out[name]["models"]["distilbert 42"]["macro_f1"] - out[name]["models"]["version 1"]["macro_f1"],
            *np.percentile(lead, [2.5, 97.5]).tolist()]
        print(name, json.dumps(out[name], indent=1), flush=True)
    if not dry:
        FILE.write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
