"""Turns one or many customers into the numbers that logistic regression needs.

Uses numpy only. Training and scoring both call design(), so they can't drift apart.
"""

import numpy as np

# Amounts of money: on a log scale, 50k to 100k counts like 500k to 1 million.
AMOUNTS = ["AMT_INCOME_TOTAL", "total_debt", "total_credit", "highest_past_overdue"]
NO_CATEGORY = "none"  # the text used when a category is missing


def learn(numbers, categories, number_names, category_names):
    """Learn limits, medians and category levels. Call this on training rows only."""
    rules = {"numbers": [], "categories": []}
    for i, name in enumerate(number_names):
        known = numbers[:, i][~np.isnan(numbers[:, i])]
        # Cut extreme values at the 1st and 99th percentile, but leave yes/no alone:
        # a rare "yes" could be cut away completely.
        yes_no = bool(np.isin(known, [0, 1]).all())
        low, high = (0.0, 1.0) if yes_no else np.percentile(known, [1, 99])
        rules["numbers"].append({
            "name": name, "low": float(low), "high": float(high), "log": name in AMOUNTS,
            "median": float(np.median(known)), "gap_column": bool(len(known) < len(numbers)),
        })
    for i, name in enumerate(category_names):
        levels = sorted(set(categories[:, i]))
        rules["categories"].append({"name": name, "levels": levels})
    return rules


def design(numbers, categories, rules):
    """Fill gaps, cut extremes, take logs, and add yes/no columns.

    Returns the matrix and, for each column, the feature it came from.
    """
    columns, owners = [], []
    for i, rule in enumerate(rules["numbers"]):
        value, gap = numbers[:, i], np.isnan(numbers[:, i])
        value = np.clip(np.where(gap, rule["median"], value), rule["low"], rule["high"])
        columns.append(np.log1p(np.maximum(value, 0)) if rule["log"] else value)
        owners.append(rule["name"])
        if rule["gap_column"]:  # keeps the fact that the value was missing
            columns.append(gap.astype(float))
            owners.append(rule["name"])
    for i, rule in enumerate(rules["categories"]):
        for level in rule["levels"]:  # one yes/no column per category level
            columns.append((categories[:, i] == level).astype(float))
            owners.append(rule["name"])
    return np.column_stack(columns), owners
