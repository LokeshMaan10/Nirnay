"""A customer that a visitor builds from fixed choices. Nothing can be typed.

The choices are written down only here: the page gets them from GET /custom-choices, and a
new session is checked against them. The first option of each choice is the default. Together
the defaults describe somebody who has just joined.
"""

from dataclasses import dataclass

from app.money import indian
from app.profiles import (
    HIGH,
    LOW,
    MEDIUM,
    NEW_TO_CREDIT,
    PROFILES,
    DemoFee,
    Profile,
    full_label,
)

KEY = "built"  # the row in the table customers that all built customers share
LABEL = "New customer, built by a visitor"
NO_FEE = "none"
MONEY = {"new": NEW_TO_CREDIT, "few": LOW, "some": MEDIUM, "many": HIGH}


@dataclass(frozen=True)
class Choice:
    label: str
    options: dict[str | int, str]  # value: what the visitor reads
    needs_fee: bool = False


def _rupees(*amounts: int) -> dict[int, str]:
    return {amount: f"{indian(amount)} rupees" for amount in amounts}


def _days_ago(never: str, *days: int) -> dict[int, str]:
    first = {0: never} if never else {}
    return first | {day: f"{day} days ago" for day in days}


# The amounts and days lie next to the limits of the policy, so a visitor can see it change.
CHOICES = {
    "credit_limit": Choice("Credit limit", _rupees(50_000, 30_000, 100_000, 200_000)),
    "status": Choice("Card", {"active": "Active", "frozen": "Frozen"}),
    "fee": Choice(
        "Fee on the card",
        {
            NO_FEE: "None",
            "late fee": "Late fee",
            "annual fee": "Annual fee",
            "foreign transaction fee": "Foreign transaction fee",
        },
    ),
    "amount": Choice("Amount", _rupees(300, 500, 501, 1_200, 2_000, 2_001, 4_500), needs_fee=True),
    "charged": Choice("Charged", _days_ago("", 5, 90, 91, 120), needs_fee=True),
    "refunded": Choice("Another fee already refunded", _days_ago("No", 60, 400)),
    "address_changed": Choice("Address changed", _days_ago("Never", 10, 60)),
    "new_cards": Choice("New cards in the last 12 months", {0: "0", 1: "1", 2: "2"}),
    "money": Choice(
        "Money situation",
        {
            "new": "New to credit",
            "few": "Few debts",
            "some": "Some debts",
            "many": "Many loans",
        },
    ),
}


def problem(chosen: dict) -> str | None:
    """Why these choices are not possible, or None. chosen has every key of CHOICES."""
    for name, choice in CHOICES.items():
        value = chosen[name]
        if choice.needs_fee and chosen["fee"] == NO_FEE:
            if value is not None:
                return f"{name} needs a fee"
        elif value not in choice.options:
            return f"{name} is not one of the choices"
    return None


def build(chosen: dict) -> Profile:
    """The same kind of facts as the eight demo customers, so everything else stays the same."""
    fees = []
    if chosen["fee"] != NO_FEE:
        fees.append(DemoFee(chosen["fee"], chosen["amount"], chosen["charged"]))
    if chosen["refunded"]:  # a separate fee, charged a month before it was refunded
        fees.append(
            DemoFee("cash withdrawal fee", 250, chosen["refunded"] + 30, chosen["refunded"])
        )
    return Profile(
        label=LABEL,
        risk=MONEY[chosen["money"]],
        fees=tuple(fees),
        status=chosen["status"],
        credit_limit=chosen["credit_limit"],
        address_changed_days_ago=chosen["address_changed"] or None,
        replaced_days_ago=(40, 200)[: chosen["new_cards"]],
    )


def profile_of(key: str | None, chosen: dict | None) -> Profile | None:
    """The facts of any session: key is customers.profile, chosen is demo_sessions.custom."""
    return build(chosen) if chosen else PROFILES.get(key)


def label_of(key: str | None, saved_label: str) -> str:
    return full_label(key) if key in PROFILES else saved_label
