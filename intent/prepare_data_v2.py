"""Build the data for version 2 of the intent model.

Run after prepare_data.py:  python intent/prepare_data_v2.py

Version 1's rows and split are kept, so both versions are compared on the same
public validation rows. The new AI-written messages are added to training only.
"""

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer

from prepare_data import NEAR_COPY
from sources import ROOT, TEST, normalise, read_examples, read_own

OUTPUT = ROOT / "data/processed/intent_v2.csv"


def closest_match(texts, others):
    """For each text, its similarity to the most similar one in others (0 to 1)."""
    # The same method as in version 1: pieces of 3 to 5 letters.
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
    vectorizer.fit(pd.concat([texts, others]))
    similarity = vectorizer.transform(texts) @ vectorizer.transform(others).T
    return pd.Series(similarity.max(axis=1).toarray().ravel(), index=texts.index)


def main():
    version_1 = pd.read_csv(ROOT / "data/processed/intent.csv")
    new = read_own(ROOT / "data/train/intent_train_ai_v2.txt").assign(source="ai_v2", split="train")
    print(f"Version 1 rows: {len(version_1)}, new AI-written training rows: {len(new)}")

    data = pd.concat([version_1, new], ignore_index=True)
    is_train = data["split"] == "train"

    # A new row must not repeat a training row or appear in public validation.
    repeated = data["text"].map(normalise).duplicated() & (data["source"] == "ai_v2")
    example = data["text"].map(normalise).isin(read_examples()) & is_train
    print(f"New rows that repeat a version 1 row, dropped: {repeated.sum()}")
    print(f"Example sentences dropped from training: {example.sum()}")
    drop = repeated | example

    # Messages used for judging must not have a near-copy in training.
    names = ["intent_test_human", "intent_test_ai", "intent_test_ai_v2", "intent_test_blind"]
    for name in names:
        path = TEST / f"{name}.txt"
        if not path.exists():
            print(f"{path.name}: not there, skipped")
            continue
        closest = closest_match(data.loc[is_train, "text"], read_own(path)["text"])
        near = closest[closest >= NEAR_COPY].index
        print(f"{path.name}: {len(near)} near-copies dropped from training "
              f"(highest similarity {closest.max():.3f})")
        drop[near] = True
    print("Dropped by source:", data.loc[drop, "source"].value_counts().to_dict())
    data = data[~drop]

    # The old human test set is now used to choose between models, never to train.
    human = read_own(TEST / "intent_test_human.txt")
    data = pd.concat([data, human.assign(source="human", split="human_validation")])
    data[["text", "label", "source", "split"]].to_csv(OUTPUT, index=False, lineterminator="\n")

    print()
    print(pd.crosstab([data["label"], data["source"]], data["split"], margins=True))

    # Checks
    texts = {name: set(rows["text"].map(normalise)) for name, rows in data.groupby("split")}
    assert not texts["train"] & texts["validation"], "a text is in training and validation"
    assert not texts["train"] & texts["human_validation"], "a human message is in training"
    before = version_1.loc[version_1["split"] == "validation", "text"].tolist()
    assert data.loc[data["split"] == "validation", "text"].tolist() == before
    print("\nChecks passed: no shared text, public validation is the same as in version 1")


if __name__ == "__main__":
    main()
