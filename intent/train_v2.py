"""Train version 2 of the intent model and check whether it beats version 1.

Run after prepare_data_v2.py:  python intent/train_v2.py

"Human validation" is the 81 messages that were version 1's test set. They are used
here to choose, so a score on them is NOT a test score for version 2.
"""

import json
from datetime import date

import joblib
import pandas as pd
import sklearn

from sources import CLASSES, ROOT
from train import CLOSE_ENOUGH, class_f1, macro_f1, make_model, threshold_table

PUBLIC_TARGET = 0.95  # share of accepted actions that must be right, public validation
HUMAN_TARGET = 0.90   # the same for human validation, which is harder and smaller
MIN_GAIN = 0.02       # version 2 must win by at least this on human validation
MAX_DROP = 0.02       # and lose no more than this on public validation


def accepted_actions(model, rows, threshold):
    """How many action predictions pass the threshold, and how many are wrong."""
    predicted = model.predict(rows["text"])
    confidence = model.predict_proba(rows["text"]).max(axis=1)
    accepted = (predicted != "other") & (confidence >= threshold)
    wrong = accepted & (predicted != rows["label"].to_numpy())
    return int(accepted.sum()), int(wrong.sum())


def main():
    data = pd.read_csv(ROOT / "data/processed/intent_v2.csv")
    train = data[data["split"] == "train"]
    public = data[data["split"] == "validation"]
    human = data[data["split"] == "human_validation"]
    print(f"Train {len(train)}, public validation {len(public)}, human validation {len(human)}\n")

    version_1 = joblib.load(ROOT / "models/intent.joblib")
    details_1 = json.loads((ROOT / "models/intent.json").read_text(encoding="utf-8"))
    settings = {"A": ("words", 10), "B": ("words+pieces", 10)}
    models = {"V1": version_1}
    for name, (features, C) in settings.items():
        models[name] = make_model(features, C).fit(train["text"], train["label"])

    print("1. SCORES (macro-F1)")
    scores = {}
    for name, model in models.items():
        on_public = model.predict(public["text"])
        on_human = model.predict(human["text"])
        scores[name] = {
            "public": macro_f1(public["label"], on_public),
            "human": macro_f1(human["label"], on_human),
        }
        print(f"   {name:<3} public validation {scores[name]['public']:.4f}   "
              f"human validation {scores[name]['human']:.4f}")
        print("       human validation, per class:", class_f1(human["label"], on_human))

    # A is simpler, so B must win by more than 0.01.
    choice = "B" if scores["B"]["human"] - scores["A"]["human"] > CLOSE_ENOUGH else "A"
    model, score = models[choice], scores[choice]
    print(f"   version 2 = {choice}\n")

    print("2. THRESHOLD FOR VERSION 2 (share of accepted actions that are right)")
    tables = {}
    for name, rows in {"public": public, "human": human}.items():
        predicted = pd.Series(model.predict(rows["text"]), index=rows.index)
        confidence = model.predict_proba(rows["text"]).max(axis=1)
        tables[name] = threshold_table(rows["label"], predicted, confidence)
    table = pd.DataFrame({
        "threshold": tables["public"]["threshold"],
        "public_accepted": tables["public"]["actions_accepted"],
        "public_correct": tables["public"]["share_correct"],
        "human_accepted": tables["human"]["actions_accepted"],
        "human_correct": tables["human"]["share_correct"],
    })
    print(table.round(4).to_string(index=False))
    good = table[(table["public_correct"] >= PUBLIC_TARGET) & (table["human_correct"] >= HUMAN_TARGET)]
    if good.empty:
        raise SystemExit("No threshold meets both targets. Nothing saved: tell the owner.")
    threshold = float(good["threshold"].min())
    print(f"   chosen: {threshold:.2f}\n")

    print("3. DOES VERSION 2 QUALIFY?")
    count_1, wrong_1 = accepted_actions(version_1, human, details_1["threshold"])
    count_2, wrong_2 = accepted_actions(model, human, threshold)
    gain = score["human"] - scores["V1"]["human"]
    drop = scores["V1"]["public"] - score["public"]
    checks = {
        "human_gain": bool(gain >= MIN_GAIN),
        "no_more_wrong_actions": bool(wrong_2 <= wrong_1),
        "public_drop": bool(drop <= MAX_DROP),
    }
    print(f"   human validation gain {gain:+.4f}, needs {MIN_GAIN:+.2f} or more: {checks['human_gain']}")
    print(f"   wrong accepted actions, human validation: V1 {wrong_1} of {count_1}, "
          f"V2 {wrong_2} of {count_2}: {checks['no_more_wrong_actions']}")
    print(f"   public validation drop {drop:+.4f}, at most {MAX_DROP:+.2f}: {checks['public_drop']}")
    qualifies = all(checks.values())
    print(f"   VERSION 2 {'QUALIFIES' if qualifies else 'DOES NOT QUALIFY'}")

    # Saved either way, under its own name: version 1's files are never touched.
    joblib.dump(model, ROOT / "models/intent_v2.joblib", compress=3)
    features, C = settings[choice]
    details = {
        "status": "experiment, not in use",
        "qualifies": qualifies,
        "checks": checks,
        "threshold": threshold,
        "settings": {"option": choice, "features": features, "C": C},
        "classes": CLASSES,
        "training_rows": len(train),
        "scikit_learn": sklearn.__version__,
        "date": date.today().isoformat(),
        "public_validation_macro_f1": round(score["public"], 4),
        "human_validation_macro_f1": round(score["human"], 4),
        "note": "Human validation was used to choose this model. It is not a test score.",
    }
    (ROOT / "models/intent_v2.json").write_text(
        json.dumps(details, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    size = (ROOT / "models/intent_v2.joblib").stat().st_size / 1e6
    print(f"\nSaved models/intent_v2.joblib ({size:.2f} MB) and models/intent_v2.json")


if __name__ == "__main__":
    main()
