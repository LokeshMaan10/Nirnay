"""Train the intent model, compare settings on validation, and save the chosen one.

Run after prepare_data.py:  python intent/train.py
This script never reads anything in data/test/.
"""

import json
from datetime import date

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.pipeline import FeatureUnion, Pipeline

from sources import CLASSES, ROOT

TARGET = 0.95      # share of accepted action predictions that must be correct
CLOSE_ENOUGH = 0.01  # settings this close count as equal, so take the simpler one


def keyword_rule(text):
    """The simple rule the model has to beat."""
    text = text.lower()
    if "limit" in text:
        return "limit_increase"
    if "fee" in text or "charge" in text:
        return "fee_refund"
    if "card" in text and any(w in text for w in ["lost", "stole", "damage", "broke", "swallow"]):
        return "card_replacement"
    return "other"


def make_model(features, C):
    """Text -> numbers (TF-IDF) -> class with a confidence (logistic regression)."""
    words = TfidfVectorizer(ngram_range=(1, 2))  # single words and pairs of words
    if features == "words":
        text_to_numbers = words
    else:
        # Pieces of 3 to 5 letters: a misspelt word still shares some pieces.
        pieces = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
        text_to_numbers = FeatureUnion([("words", words), ("pieces", pieces)])
    # "balanced" makes a mistake on a small class cost more than one on "other".
    classifier = LogisticRegression(C=C, class_weight="balanced", max_iter=5000)
    return Pipeline([("features", text_to_numbers), ("classifier", classifier)])


def macro_f1(true, predicted):
    """F1 of each class, then the plain average, so every class counts the same."""
    return f1_score(true, predicted, labels=CLASSES, average="macro", zero_division=0)


def class_f1(true, predicted):
    scores = f1_score(true, predicted, labels=CLASSES, average=None, zero_division=0)
    return dict(zip(CLASSES, scores.round(4).tolist()))


def threshold_table(true, predicted, confidence):
    """For each threshold: how many action predictions pass, and how many are right."""
    action = predicted != "other"
    rows = []
    for threshold in np.arange(0.30, 0.901, 0.05).round(2):
        accepted = action & (confidence >= threshold)
        rows.append({
            "threshold": float(threshold),
            "actions_accepted": int(accepted.sum()),
            "share_correct": (true == predicted)[accepted].mean(),
            "share_of_actions_accepted": accepted.sum() / action.sum(),
            # "other" is never held back, so only unsure actions lead to a question.
            "share_of_messages_accepted": 1 - (action & ~accepted).mean(),
        })
    return pd.DataFrame(rows)


def main():
    data = pd.read_csv(ROOT / "data/processed/intent.csv")
    train = data[data["split"] == "train"]
    validation = data[data["split"] == "validation"]
    print(f"Train {len(train)} rows, validation {len(validation)} rows\n")

    print("1. BASELINES (validation)")
    biggest = train["label"].mode()[0]
    baselines = {
        f"always '{biggest}'": pd.Series(biggest, index=validation.index),
        "keyword rule": validation["text"].map(keyword_rule),
    }
    for name, predicted in baselines.items():
        print(f"   {name:<16} macro-F1 {macro_f1(validation['label'], predicted):.4f}",
              class_f1(validation["label"], predicted))

    def score(features, C, rows=train):
        model = make_model(features, C).fit(rows["text"], rows["label"])
        return model, macro_f1(validation["label"], model.predict(validation["text"]))

    print("\n2. FEATURES (C = 1)")
    by_features = {name: score(name, 1)[1] for name in ["words", "words+pieces"]}
    for name, value in by_features.items():
        print(f"   {name:<16} macro-F1 {value:.4f}")
    # Words alone is simpler: use pieces only if they win by more than 0.01.
    gain = by_features["words+pieces"] - by_features["words"]
    features = "words+pieces" if gain > CLOSE_ENOUGH else "words"
    print(f"   chosen: {features}")

    print("\n3. C (smaller = simpler model)")
    by_c = {C: score(features, C)[1] for C in [0.3, 1, 3, 10]}
    for C, value in by_c.items():
        print(f"   C = {C:<12} macro-F1 {value:.4f}")
    C = min(c for c, value in by_c.items() if value >= max(by_c.values()) - CLOSE_ENOUGH)
    print(f"   chosen: {C}")

    print("\n4. DO THE AI SENTENCES HELP? (limit_increase F1 on validation rows that are not AI)")
    real = validation[validation["source"] != "ai"]
    limit_f1 = {}
    for name, rows in {"with AI": train, "without AI": train[train["source"] != "ai"]}.items():
        predicted = score(features, C, rows)[0].predict(real["text"])
        limit_f1[name] = class_f1(real["label"], predicted)["limit_increase"]
        print(f"   {name:<16} {limit_f1[name]:.4f}   (macro-F1 {macro_f1(real['label'], predicted):.4f})")
    keep_ai = limit_f1["with AI"] >= limit_f1["without AI"]
    print(f"   keep them: {keep_ai}")

    final_rows = train if keep_ai else train[train["source"] != "ai"]
    model, final_f1 = score(features, C, final_rows)
    predicted = pd.Series(model.predict(validation["text"]), index=validation.index)
    confidence = model.predict_proba(validation["text"]).max(axis=1)

    print("\n5. CHOSEN MODEL (validation)")
    per_class = class_f1(validation["label"], predicted)
    print(f"   macro-F1 {final_f1:.4f}", per_class)
    print(pd.crosstab(validation["label"], predicted, rownames=["true"], colnames=["predicted"]))

    print("\n6. STYLE TRAP")
    names = model["features"].get_feature_names_out()
    for label, weights in zip(model["classifier"].classes_, model["classifier"].coef_):
        top = [str(names[i]) for i in weights.argsort()[::-1][:15]]
        print(f"   {label}: {top}")
    for source, action in [("banking77", "fee_refund"), ("clinc150", "limit_increase")]:
        rows = (validation["source"] == source) & (validation["label"] == "other")
        wrong = (predicted[rows] == action).sum()
        print(f"   {source} 'other' rows predicted {action}: {wrong} of {rows.sum()}")

    print("\n7. THRESHOLD (validation)")
    table = threshold_table(validation["label"], predicted, confidence)
    print(table.round(4).to_string(index=False))
    good = table[table["share_correct"] >= TARGET]
    if good.empty:
        raise SystemExit("No threshold reaches 95%. Nothing saved: tell PLAN.")
    threshold = good["threshold"].min()
    print(f"   chosen: {threshold:.2f}")

    folder = ROOT / "models"
    folder.mkdir(exist_ok=True)
    joblib.dump(model, folder / "intent.joblib", compress=3)
    details = {
        "threshold": threshold,
        "settings": {"features": features, "C": C, "ai_sentences": bool(keep_ai)},
        "classes": CLASSES,
        "training_rows": len(final_rows),
        "scikit_learn": sklearn.__version__,
        "date": date.today().isoformat(),
        "validation": {"rows": len(validation), "macro_f1": round(final_f1, 4), "class_f1": per_class},
    }
    (folder / "intent.json").write_text(json.dumps(details, indent=2) + "\n", encoding="utf-8")
    size = (folder / "intent.joblib").stat().st_size / 1e6
    print(f"\nSaved models/intent.joblib ({size:.2f} MB) and models/intent.json")


if __name__ == "__main__":
    main()
