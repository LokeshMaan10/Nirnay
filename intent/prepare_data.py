"""Build the training and validation data for the intent model.

Run from the project root:  python intent/prepare_data.py
"""

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.model_selection import train_test_split

from sources import NEAR_MISS, ROOT, TEST, add_label, normalise, read_examples, read_own, read_public

SEED = 42
PER_NEAR_MISS = 25   # many, because these are the easy ones to confuse
PER_OTHER = 4        # few, because there are about 190 of these intents
NEAR_COPY = 0.90     # similarity from which a sentence counts as a near-copy
OUTPUT = ROOT / "data/processed/intent.csv"


def load_public():
    """Public training rows. The public test files are never read here."""
    clinc = pd.concat([read_public("clinc150", "train"), read_public("clinc150", "validation")])
    return pd.concat([add_label(read_public("banking77", "train")), add_label(clinc)])


def sample_other(public):
    """Keep all action rows, but only some rows of each "other" intent."""
    parts = [public[public["label"] != "other"]]
    for (source, intent), rows in public[public["label"] == "other"].groupby(["source", "intent"]):
        if intent == "oos":  # CLINC150's own "none of these" sentences: keep all
            parts.append(rows)
        else:
            wanted = PER_NEAR_MISS if intent in NEAR_MISS[source] else PER_OTHER
            parts.append(rows.sample(wanted, random_state=SEED))
    return pd.concat(parts)


def drop_duplicates(data):
    key = data["text"].map(normalise)
    # The same text with two classes would teach the model a contradiction.
    clash = data.groupby(key)["label"].transform("nunique") > 1
    print(f"Same text with two classes, all copies dropped: {clash.sum()} rows")
    for text, labels in data[clash].groupby(key[clash])["label"]:
        print(f"   {text!r}: {sorted(set(labels))}")
    repeated = key.duplicated() & ~clash
    print(f"Exact duplicates dropped: {repeated.sum()} rows")
    return data[~clash & ~repeated]


def drop_near_copies(data):
    """Drop public rows that nearly match a test sentence, or the test is too easy."""
    names = ["intent_test_human.txt", "intent_test_ai.txt", "intent_test_blind.txt"]
    paths = [TEST / name for name in names if (TEST / name).exists()]
    print("Test files used for the near-copy check only:", [path.name for path in paths])
    test_text = pd.concat([read_own(path) for path in paths])["text"]

    # Pieces of 3 to 5 letters still match when a word is misspelt or changed.
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
    vectorizer.fit(pd.concat([data["text"], test_text]))
    # TF-IDF rows have length 1, so this product is the cosine similarity.
    similarity = vectorizer.transform(data["text"]) @ vectorizer.transform(test_text).T
    closest = similarity.max(axis=1).toarray().ravel()
    near = closest >= NEAR_COPY

    public = data["source"].isin(["banking77", "clinc150"]).to_numpy()
    print(f"Highest similarity between a public row and a test sentence: {closest[public].max():.3f}")
    print(f"Public rows dropped as near-copies of a test sentence: {(near & public).sum()}")
    print(f"Our own rows that are near-copies (kept, should be 0): {(near & ~public).sum()}")
    return data[~(near & public)]


def drop_examples(data):
    found = data["text"].map(normalise).isin(read_examples())
    print(f"Example sentences dropped: {found.sum()}")
    return data[~found]


def main():
    public = sample_other(load_public())
    human = read_own(ROOT / "data/train/intent_train_human.txt").assign(source="own_human")
    ai_lines = (ROOT / "data/train/limit_increase_ai.txt").read_text(encoding="utf-8-sig").splitlines()
    ai = pd.DataFrame({"text": [line.strip() for line in ai_lines if line.strip()]})
    ai = ai.assign(label="limit_increase", source="ai")

    data = pd.concat([public, human, ai])[["text", "label", "source"]].reset_index(drop=True)
    print(f"Rows before cleaning: {len(data)}")
    data = drop_duplicates(data)
    data = drop_near_copies(data)
    data = drop_examples(data)
    print(f"Rows after cleaning: {len(data)}\n")

    # Stratify on class and source together, so both parts have the same mix.
    train, validation = train_test_split(
        data, test_size=0.20, random_state=SEED, stratify=data["label"] + "/" + data["source"]
    )
    data = pd.concat([train.assign(split="train"), validation.assign(split="validation")])
    data = data.sort_index()

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(OUTPUT, index=False, lineterminator="\n")

    print(pd.crosstab([data["label"], data["source"]], data["split"], margins=True))

    # Checks
    texts = {name: set(rows["text"].map(normalise)) for name, rows in data.groupby("split")}
    assert not texts["train"] & texts["validation"], "a text is in both splits"
    assert data.groupby("split")["label"].nunique().eq(4).all(), "a class is missing from a split"
    other = data[data["label"] == "other"].groupby("split")["source"].unique()
    assert all({"banking77", "clinc150"} <= set(sources) for sources in other)
    print("\nChecks passed: no shared text, all classes in both splits, 'other' has both sources")


if __name__ == "__main__":
    main()
