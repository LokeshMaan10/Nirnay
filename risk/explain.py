"""Score one customer with the saved LightGBM model and give the main reasons in plain words.

Needs only numpy and lightgbm (which brings scipy), so the server can use it later.
Try it with a made-up customer:  python risk/explain.py

The result supports a human reviewer. It decides nothing, and the reasons are the
model's own: they describe the score, not why a person would or would not pay.
"""

import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np

MODELS = Path(__file__).resolve().parent.parent / "models"
FILES = {1: "risk", 2: "risk_v2"}  # version 2 was trained on rebalanced rows
RAISE, LOWER = 3, 2  # how many reasons to show for each direction
SMALLEST = 0.05  # reasons with a smaller effect on the raw score are not shown

# Features that describe one fact are added up and shown as one reason.
FACTS = {
    "external": ["EXT_SOURCE_1", "EXT_SOURCE_2", "EXT_SOURCE_3", "external_average",
                 "external_lowest", "external_highest", "external_missing"],
    "income": ["AMT_INCOME_TOTAL"],
    "work": ["years_employed", "not_employed"],
    "enquiries": ["AMT_REQ_CREDIT_BUREAU_YEAR"],
    "history": ["has_bureau_record", "bureau_loans", "closed_share", "loan_types", "years_since_oldest_loan"],
    "recent": ["bureau_active_loans", "years_since_newest_loan", "loans_last_year"],
    "debt": ["total_debt", "total_credit", "debt_to_credit", "debt_to_income"],
    "overdue": ["bureau_any_overdue", "highest_past_overdue", "times_prolonged"],
    "cards": ["cards", "active_cards", "card_debt_to_limit"],
    "refusals": ["refused_share", "latest_refused", "refusals_last_2_years",
                 "years_since_latest_refusal", "latest_status", "latest_reject_reason"],
    "earlier": ["has_earlier_application", "earlier_applications", "approved_share", "cancelled_share",
                "applications_last_year", "years_since_latest_application", "granted_to_asked",
                "card_applications", "latest_yield_group", "latest_product"],
}
FACT_OF = {feature: fact for fact, features in FACTS.items() for feature in features}
BUREAU = ["history", "recent", "debt", "overdue", "cards"]
EARLIER = ["refusals", "earlier"]


def say(fact, c):
    """One plain, neutral sentence per fact. c: the customer's values, any may be missing."""
    def known(*names):
        return all(c.get(n) is not None and c[n] == c[n] for n in names)  # NaN is not equal to itself

    if fact == "no_bureau":
        return "No credit bureau record" if known("has_bureau_record") else "Credit bureau record is not known"
    if fact == "no_earlier":
        return "No earlier application with the lender" if known("has_earlier_application") else "Earlier applications are not known"
    if fact == "external":
        if not known("external_average"):
            return "No external credit score is available"
        return f"External credit scores average {c['external_average']:.2f} (0 to 1, higher usually means lower risk)"
    if fact == "income":
        return f"Yearly income is {c['AMT_INCOME_TOTAL']:,.0f}" if known("AMT_INCOME_TOTAL") else "Income is not known"
    if fact == "work":
        if known("years_employed"):
            return f"In the current job for {c['years_employed']:.1f} years"
        return "Not employed" if c.get("not_employed") == 1 else "Time in the current job is not known"
    if fact == "enquiries":
        if not known("AMT_REQ_CREDIT_BUREAU_YEAR"):
            return "Number of credit bureau enquiries is not known"
        return f"Credit bureau enquiries in the last year: {c['AMT_REQ_CREDIT_BUREAU_YEAR']:.0f}"
    if fact == "history":
        if not known("bureau_loans", "years_since_oldest_loan"):
            return "Length of the bureau record is not known"
        return f"Loans on the bureau record: {c['bureau_loans']:.0f}, oldest {c['years_since_oldest_loan']:.1f} years ago"
    if fact == "recent":
        if not known("bureau_active_loans", "loans_last_year"):
            return "Number of active and recent loans is not known"
        return f"Active loans: {c['bureau_active_loans']:.0f}, opened in the last year: {c['loans_last_year']:.0f}"
    if fact == "debt":
        if not known("debt_to_credit"):
            return "Current debt is not known"
        if c["debt_to_credit"] <= 0:
            return "Owes nothing on the bureau record"
        return f"Still owes {c['debt_to_credit']:.0%} of the credit on the bureau record"
    if fact == "overdue":
        if not known("bureau_any_overdue"):
            return "Overdue amounts are not known"
        if c["bureau_any_overdue"] == 1:
            return "Has an overdue amount now"
        late = known("highest_past_overdue") and c["highest_past_overdue"] > 0
        return "Nothing overdue now, but has been overdue before" if late else "No overdue amount on record"
    if fact == "cards":
        if not known("cards", "active_cards"):
            return "Number of credit cards is not known"
        return f"Credit cards on the bureau record: {c['cards']:.0f}, active: {c['active_cards']:.0f}"
    if fact == "refusals":
        if not known("refused_share"):
            return "Refused applications are not known"
        return f"{c['refused_share']:.0%} of earlier applications were refused"
    if not known("earlier_applications", "applications_last_year"):
        return "Number of earlier applications is not known"
    return f"Earlier applications: {c['earlier_applications']:.0f}, in the last year: {c['applications_last_year']:.0f}"


class RiskModel:
    def __init__(self, version=2, folder=MODELS):
        self.version = version
        self.details = json.loads((folder / f"{FILES[version]}.json").read_text(encoding="utf-8"))
        self.numbers = self.details["numbers"]
        self.categories = self.details["categories"]  # {name: list of levels}
        self.features = [*self.numbers, *self.categories]
        self.model = lgb.Booster(model_file=str(folder / f"{FILES[version]}.txt"))

    def inputs(self, customers):
        """A list of dicts becomes a table of numbers. Unknown values stay missing (NaN)."""
        table = np.full((len(customers), len(self.features)), np.nan)
        for row, customer in enumerate(customers):
            for column, name in enumerate(self.features):
                value = customer.get(name)
                if value is None or value != value:  # NaN is not equal to itself
                    continue
                if name in self.categories:  # a category becomes its place in the list
                    levels = self.categories[name]
                    value = levels.index(value) if value in levels else np.nan
                table[row, column] = value
        return table

    def raw_scores(self, table):
        """Log-odds: 0 means 50% risk, negative means less."""
        return self.model.predict(table, raw_score=True)

    def contributions(self, table):
        """How much each feature adds to the raw score. The last column is the start."""
        return self.model.predict(table, pred_contrib=True)

    def band(self, probability):
        if probability < self.details["bands"]["low_below"]:
            return "Low"
        return "Medium" if probability < self.details["bands"]["high_from"] else "High"

    def explain(self, customer):
        """customer: a dict of feature values. Leave out, or use None, for unknown ones."""
        table = self.inputs([customer])
        raw = float(self.raw_scores(table)[0])
        *parts, start = self.contributions(table)[0]
        if abs(start + sum(parts) - raw) > 1e-6:
            raise ValueError("The contributions do not add up to the raw score")

        # Add up the features behind one fact. Without a record, all its gaps are one fact.
        facts = {}
        for feature, part in zip(self.features, parts):
            fact = FACT_OF[feature]
            if fact in BUREAU and not customer.get("has_bureau_record"):
                fact = "no_bureau"
            if fact in EARLIER and not customer.get("has_earlier_application"):
                fact = "no_earlier"
            facts[fact] = facts.get(fact, 0.0) + float(part)
        order = sorted(facts, key=facts.get, reverse=True)
        raises = [say(f, customer) for f in order if facts[f] >= SMALLEST][:RAISE]
        lowers = [say(f, customer) for f in order[::-1] if facts[f] <= -SMALLEST][:LOWER]
        probability = float(1 / (1 + np.exp(-raw)))
        return {
            "probability": round(probability, 4),
            "band": self.band(probability),
            "raises": raises,
            "lowers": lowers,
            "note": None if raises or lowers else "No single fact stands out",
            "parts": {f: round(facts[f], 3) for f in order},
        }


# Invented for testing. Not a real person.
MADE_UP = {
    "EXT_SOURCE_2": 0.35, "EXT_SOURCE_3": 0.62, "external_average": 0.485,
    "external_lowest": 0.35, "external_highest": 0.62, "external_missing": 1,
    "AMT_INCOME_TOTAL": 180000, "years_employed": 1.5, "not_employed": 0,
    "has_bureau_record": 1, "bureau_loans": 6, "bureau_active_loans": 4, "bureau_any_overdue": 0,
    "years_since_newest_loan": 0.3, "years_since_oldest_loan": 5.2, "loans_last_year": 2,
    "loan_types": 2, "closed_share": 0.33, "times_prolonged": 0, "highest_past_overdue": 0,
    "total_debt": 420000, "total_credit": 600000, "debt_to_credit": 0.7, "debt_to_income": 2.33,
    "cards": 2, "active_cards": 2, "card_debt_to_limit": 0.8,
    "has_earlier_application": 1, "earlier_applications": 5, "refused_share": 0.6,
    "approved_share": 0.4, "cancelled_share": 0.0, "latest_refused": 1,
    "applications_last_year": 3, "refusals_last_2_years": 3, "years_since_latest_application": 0.4,
    "years_since_latest_refusal": 0.4, "granted_to_asked": 1.0, "card_applications": 1,
    "latest_status": "Refused", "latest_reject_reason": "HC", "latest_yield_group": "XNA",
    "latest_product": "Cash", "AMT_REQ_CREDIT_BUREAU_YEAR": 3,
}

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(RiskModel().explain(MADE_UP), indent=2))
