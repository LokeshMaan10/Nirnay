"""Version 2, first step: new test people, and weights that rebalance the training rows.

    python risk/rebalance.py

Why: version 1 puts far more young people than older people in the High band, also among
people who paid back. Weighting the training rows so that every age and gender group has
the same default rate makes the model rely less on facts that stand in for age or gender.

Age and gender are used here for the weights, and later to check the gaps. They are never
features and are not needed to score a customer.
"""

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from common import ROOT, load_rows

SPLIT = ROOT / "data/splits/risk_v2_split.csv"  # not in git
TEST_PEOPLE = 45_000
AGE_GROUPS = ["20-29", "30-39", "40-49", "50-59", "60+"]


def make_split():
    """Take new test people out of the old train part. The old test rows are not used."""
    train = load_rows("train")
    keep, test = train_test_split(train[["SK_ID_CURR"]], test_size=TEST_PEOPLE, stratify=train["TARGET"], random_state=43)
    split = pd.concat([keep.assign(split="train_v2"), test.assign(split="test_v2")]).sort_values("SK_ID_CURR")
    split.to_csv(SPLIT, index=False, lineterminator="\n")


def load_v2(part):
    """part: train_v2 or test_v2."""
    split = pd.read_csv(SPLIT)
    wanted = split.loc[split["split"] == part, "SK_ID_CURR"]
    rows = load_rows("train")
    return rows[rows["SK_ID_CURR"].isin(wanted)].reset_index(drop=True)


def age_group(rows):
    return pd.cut(rows["age"], [20, 30, 40, 50, 60, 200], right=False, labels=AGE_GROUPS).astype(str)


def gender(rows):
    return rows["CODE_GENDER"].map({"F": "Women", "M": "Men"})  # unknown stays missing


def weights(rows):
    """weight = share of the group x share of the outcome / share of (group and outcome)

    Example: if a group defaults more often than average, its defaulters get a weight
    below 1 and its non-defaulters a weight above 1, until its rate is the average.
    """
    known = gender(rows).notna()
    group = (age_group(rows) + " " + gender(rows))[known]
    outcome = rows.loc[known, "TARGET"]
    share_group = group.map(group.value_counts(normalize=True))
    share_outcome = outcome.map(outcome.value_counts(normalize=True))
    both = group + outcome.astype(str)
    share_both = both.map(both.value_counts(normalize=True))
    weight = pd.Series(1.0, index=rows.index)  # unknown gender: weight 1
    weight[known] = share_group * share_outcome / share_both
    return weight.to_numpy()


def main():
    make_split()
    train, test = load_v2("train_v2"), load_v2("test_v2")
    old_test = {*load_rows("test")["SK_ID_CURR"], *load_rows("demo")["SK_ID_CURR"], *load_rows("validation")["SK_ID_CURR"]}
    ids = [set(train["SK_ID_CURR"]), set(test["SK_ID_CURR"])]
    assert len(test) == TEST_PEOPLE and len(train) == 215_257 - TEST_PEOPLE
    assert not ids[0] & ids[1] and not (ids[0] | ids[1]) & old_test
    for name, rows in [("train_v2", train), ("test_v2", test)]:
        print(f"{name}: {len(rows):,} people, default rate {rows['TARGET'].mean():.4f}")

    weight = weights(train)
    print(f"\nWeights on train_v2: {weight.min():.3f} to {weight.max():.3f}, average {weight.mean():.4f}")
    print("People with unknown gender (weight 1):", int(gender(train).isna().sum()))
    print(f"Default rate over all rows: {train['TARGET'].mean():.4f} before, {np.average(train['TARGET'], weights=weight):.4f} after")
    data = pd.DataFrame({"group": age_group(train) + " " + gender(train), "true": train["TARGET"], "w": weight})
    data["true_w"] = data["true"] * data["w"]
    table = data.groupby("group").agg(people=("true", "size"), before_pct=("true", "mean"), w=("w", "sum"), true_w=("true_w", "sum"))
    table["before_pct"] *= 100
    table["after_pct"] = 100 * table["true_w"] / table["w"]
    for outcome, name in [(0, "weight_paid"), (1, "weight_default")]:
        table[name] = data[data["true"] == outcome].groupby("group")["w"].first()
    print("\nDefault rate per group, before and after weighting:")
    print(table.drop(columns=["w", "true_w"]).round(3).to_string())


if __name__ == "__main__":
    main()
