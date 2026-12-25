"""Split the Home Credit applicants into train / validation / test.

Run once, before any analysis:  python analysis/make_split.py
"""

from pathlib import Path

import pandas as pd
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data/raw/home_credit/application_train.csv"
OUTPUT = ROOT / "data/splits/home_credit_split.csv"
SEED = 42  # a fixed seed gives the same split on every run


def main():
    # Read only the id and the answer, so nothing else can be looked at here.
    people = pd.read_csv(SOURCE, usecols=["SK_ID_CURR", "TARGET"])

    # train_test_split makes two pieces, so we call it twice.
    # First: 70% train, 30% left over. "stratify" keeps the default rate equal.
    train, rest = train_test_split(
        people, train_size=0.70, stratify=people["TARGET"], random_state=SEED
    )
    # Second: cut the 30% in half, which gives 15% and 15% of everyone.
    validation, test = train_test_split(
        rest, test_size=0.50, stratify=rest["TARGET"], random_state=SEED
    )

    result = pd.concat(
        [
            train.assign(split="train"),
            validation.assign(split="validation"),
            test.assign(split="test"),
        ]
    ).sort_values("SK_ID_CURR")

    # TARGET is left out of the file: it only says who is in which part.
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    result[["SK_ID_CURR", "split"]].to_csv(OUTPUT, index=False, lineterminator="\n")

    for name in ["train", "validation", "test"]:
        part = result[result["split"] == name]
        print(f"{name:<11}{len(part):>8,} rows   default rate {part['TARGET'].mean():.4%}")
    print(f"{'total':<11}{len(result):>8,} rows   default rate {result['TARGET'].mean():.4%}")


if __name__ == "__main__":
    main()
