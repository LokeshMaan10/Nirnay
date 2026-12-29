"""Eight invented demo customers. None of them is a real person or a row from a dataset.

Only basic facts are written down. Everything that can be calculated from them is
calculated, so the inputs of the risk model always agree with each other.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class DemoFee:
    kind: str
    amount: int
    days_ago: int
    refunded_days_ago: int | None = None


@dataclass(frozen=True)
class Profile:
    label: str
    risk: dict
    fees: tuple[DemoFee, ...] = ()
    status: str = "active"
    credit_limit: int = 50_000
    address_changed_days_ago: int | None = None
    replaced_days_ago: tuple[int, ...] = ()
    bills_on_time: int | None = None  # of the last 12; only shown to the reviewer


def risk_inputs(
    external: tuple[float, ...],  # external credit scores, 0 to 1
    income: int,  # a year
    years_employed: float,
    loans: int = 0,
    active_loans: int = 0,
    loans_last_year: int = 0,
    loan_types: int = 1,
    newest_loan_years: float = 0.0,
    oldest_loan_years: float = 0.0,
    credit: int = 0,  # all loans together
    debt: int = 0,  # still owed
    cards: int = 0,
    active_cards: int = 0,
    card_limit: int = 0,
    card_debt: int = 0,
    past_overdue: int = 0,  # highest amount that was ever overdue
    applications: int = 0,
    approved: int = 0,
    refused: int = 0,  # the rest were cancelled
    applications_last_year: int = 0,
    latest_application_years: float = 0.0,
    latest_refused: bool = False,
    enquiries: int = 0,
) -> dict:
    """The features of the risk model, by the same definitions as risk/features.py."""
    facts = {
        "external_average": sum(external) / len(external),
        "external_lowest": min(external),
        "external_highest": max(external),
        "external_missing": 3 - len(external),
        "AMT_INCOME_TOTAL": income,
        "years_employed": years_employed,
        "not_employed": 0,
        "AMT_REQ_CREDIT_BUREAU_YEAR": enquiries,
        "has_bureau_record": int(loans > 0),
        "has_earlier_application": int(applications > 0),
    }
    # EXT_SOURCE_1 is the one that is missing most often, so fill from the last.
    for number, score in zip((2, 3, 1), external, strict=False):
        facts[f"EXT_SOURCE_{number}"] = score
    if loans:
        facts |= {
            "bureau_loans": loans,
            "bureau_active_loans": active_loans,
            "closed_share": (loans - active_loans) / loans,
            "loans_last_year": loans_last_year,
            "loan_types": loan_types,
            "years_since_newest_loan": newest_loan_years,
            "years_since_oldest_loan": oldest_loan_years,
            "total_credit": credit,
            "total_debt": debt,
            "debt_to_credit": debt / credit,
            "debt_to_income": debt / income,
            "bureau_any_overdue": 0,
            "highest_past_overdue": past_overdue,
            "times_prolonged": 0,
            "cards": cards,
            "active_cards": active_cards,
        }
        if card_limit:
            facts["card_debt_to_limit"] = card_debt / card_limit
    if applications:
        facts |= {
            "earlier_applications": applications,
            "approved_share": approved / applications,
            "refused_share": refused / applications,
            "cancelled_share": (applications - approved - refused) / applications,
            "applications_last_year": applications_last_year,
            "years_since_latest_application": latest_application_years,
            "latest_refused": int(latest_refused),
            "latest_status": "Refused" if latest_refused else "Approved",
        }
    return facts


LOW = risk_inputs(
    external=(0.72, 0.70, 0.75),
    income=900_000,
    years_employed=9.0,
    loans=4,
    active_loans=1,
    loan_types=2,
    newest_loan_years=2.5,
    oldest_loan_years=7.0,
    credit=800_000,
    debt=80_000,
    cards=1,
    active_cards=1,
    card_limit=100_000,
    card_debt=10_000,
    applications=2,
    approved=2,
    latest_application_years=2.5,
)
MEDIUM = risk_inputs(
    external=(0.40, 0.44),
    income=480_000,
    years_employed=4.0,
    loans=5,
    active_loans=2,
    loans_last_year=1,
    loan_types=2,
    newest_loan_years=0.8,
    oldest_loan_years=5.0,
    credit=600_000,
    debt=240_000,
    cards=2,
    active_cards=1,
    card_limit=80_000,
    card_debt=32_000,
    applications=4,
    approved=3,
    refused=1,
    applications_last_year=1,
    latest_application_years=0.8,
    enquiries=1,
)
HIGH = risk_inputs(
    external=(0.22, 0.30),
    income=300_000,
    years_employed=0.7,
    loans=7,
    active_loans=5,
    loans_last_year=4,
    loan_types=2,
    newest_loan_years=0.1,
    oldest_loan_years=3.0,
    credit=700_000,
    debt=560_000,
    cards=3,
    active_cards=3,
    card_limit=120_000,
    card_debt=108_000,
    past_overdue=9_000,
    applications=6,
    approved=2,
    refused=3,
    applications_last_year=4,
    latest_application_years=0.1,
    latest_refused=True,
    enquiries=5,
)
NEW_TO_CREDIT = risk_inputs(external=(0.48,), income=420_000, years_employed=1.5)

# The key is saved in the database. Changing a label is fine, changing a key is not.
PROFILES = {
    "small_fee": Profile(
        "a small late fee", LOW, (DemoFee("late fee", 300, 12),), bills_on_time=11
    ),
    "medium_fee": Profile(
        "a foreign transaction fee",
        MEDIUM,
        (DemoFee("foreign transaction fee", 1_200, 20),),
        credit_limit=80_000,
        bills_on_time=12,
    ),
    "large_fee": Profile(
        "a large annual fee",
        LOW,
        (DemoFee("annual fee", 4_500, 30),),
        credit_limit=200_000,
        bills_on_time=12,
    ),
    "two_fees": Profile(
        "two different fees",
        NEW_TO_CREDIT,
        (DemoFee("late fee", 300, 8), DemoFee("cash withdrawal fee", 450, 25)),
        credit_limit=30_000,
        bills_on_time=11,
    ),
    "old_fee": Profile(
        "an old fee, two new cards this year",
        MEDIUM,
        (DemoFee("late fee", 400, 120),),
        replaced_days_ago=(40, 200),
        bills_on_time=11,
    ),
    "recent_refund": Profile(
        "a fee refunded two months ago",
        MEDIUM,
        (DemoFee("late fee", 350, 10), DemoFee("cash withdrawal fee", 250, 100, 60)),
        bills_on_time=10,
    ),
    "new_address": Profile(
        "a new address, many loans",
        HIGH,
        (DemoFee("over-limit fee", 500, 15),),
        credit_limit=40_000,
        address_changed_days_ago=10,
        bills_on_time=8,
    ),
    "frozen": Profile(
        "a frozen card", HIGH, (DemoFee("late fee", 300, 5),), status="frozen", bills_on_time=8
    ),
}


def full_label(key: str) -> str:
    return f"Demo customer {list(PROFILES).index(key) + 1}: {PROFILES[key].label}"
