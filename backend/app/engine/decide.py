"""Decide what happens with one request.

1. The policy rules give a tier and an outcome.
2. The trust check gives a tier too. The stricter (higher) of the two counts.
3. At tier 1 nothing happens before the OTP. At tier 2 and 3 a human takes over.
"""

import math
from datetime import date

from app.engine import policy
from app.engine.types import Account, Decision, Request, Risk

INTENTS = ("fee_refund", "card_replacement", "limit_increase", "other")
STATUSES = ("active", "frozen", "fraud_review")

HUMAN = "A person from our team will look at your request."
ASK_HUMAN = "If you disagree, you can ask for a person to look at it."
MESSAGES = {
    "bad_input": HUMAN,
    "trust_check": HUMAN,
    "account_blocked": HUMAN,
    "other_request": HUMAN,
    "intent_unclear": "Is this about a fee refund, a new card or a higher credit limit?",
    "intent_still_unclear": HUMAN,
    "fee_unclear": "Which fee do you mean?",
    "fee_not_found": f"We can't find this fee on your account. {ASK_HUMAN}",
    "fee_already_refunded": f"This fee has already been refunded. {ASK_HUMAN}",
    "fee_too_old": f"This fee is more than {policy.FEE_MAX_AGE_DAYS} days old, "
    f"so we can't refund it automatically. {ASK_HUMAN}",
    "fee_recent_refund": HUMAN,
    "fee_small": "Your fee will be refunded.",
    "fee_medium": "Your fee will be refunded.",
    "fee_large": HUMAN,
    "card_reason_unclear": "What happened to your card: lost, stolen, damaged or swallowed?",
    "card_address_changed": HUMAN,
    "card_many_replacements": HUMAN,
    "card_ok": "We will send you a new card.",
    "limit_unclear": "Which credit limit would you like? It must be above your current one.",
    "limit_human": HUMAN,
}
OTP_MESSAGE = "Please enter the one-time code we sent you."


def decide(
    request: Request, account: Account, today: date, trust_tier: int = 0, risk: Risk | None = None
) -> Decision:
    try:
        valid = _is_valid(request, account, today, trust_tier)
    except (AttributeError, TypeError, ValueError):
        valid = False
    if not valid:
        # Unknown or impossible input is never acted on.
        return _decision(3, "escalated", "human", "bad_input")

    policy_tier, outcome, reason = _policy(request, account, today)
    tier = max(policy_tier, trust_tier)

    if trust_tier >= 2 and outcome != "escalated":
        outcome, reason = "escalated", "trust_check"
    # The risk is only passed on to the reviewer. No rule above or below reads it.
    shown_risk = risk if request.intent == "limit_increase" else None

    if outcome == "escalated":
        return _decision(tier, outcome, "human", reason, shown_risk)
    if outcome == "needs_info":
        return _decision(tier, outcome, "ask_customer", reason)
    if tier == 1 and request.otp_passed is not True:
        return _decision(tier, None, "ask_otp", reason)
    return _decision(tier, outcome, "act", reason)


def _policy(request: Request, account: Account, today: date) -> tuple[int, str, str]:
    """The table from the policy: tier, outcome, reason. The first rule that fits counts."""
    if account.status != "active":
        return 3, "escalated", "account_blocked"
    if request.intent == "other":
        return 3, "escalated", "other_request"
    if request.confidence < policy.INTENT_THRESHOLD:
        if request.asked_before:
            return 3, "escalated", "intent_still_unclear"
        return 3, "needs_info", "intent_unclear"
    rules = {
        "fee_refund": _fee_refund,
        "card_replacement": _card_replacement,
        "limit_increase": _limit_increase,
    }
    return rules[request.intent](request, account, today)


def _fee_refund(request: Request, account: Account, today: date) -> tuple[int, str, str]:
    if request.fee_id is None:
        return 3, "needs_info", "fee_unclear"
    fee = next((f for f in account.fees if f.id == request.fee_id), None)
    if fee is None:
        return 0, "declined", "fee_not_found"
    if fee.refunded_on is not None:
        return 0, "declined", "fee_already_refunded"
    if (today - fee.charged_on).days > policy.FEE_MAX_AGE_DAYS:
        return 0, "declined", "fee_too_old"
    refunds = [f.refunded_on for f in account.fees if f.refunded_on is not None]
    if any((today - day).days <= policy.FEE_REFUND_WAIT_DAYS for day in refunds):
        return 2, "escalated", "fee_recent_refund"
    if fee.amount <= policy.FEE_AUTOMATIC_UP_TO:
        return 0, "approved", "fee_small"
    if fee.amount <= policy.FEE_OTP_UP_TO:
        return 1, "approved", "fee_medium"
    return 2, "escalated", "fee_large"


def _card_replacement(request: Request, account: Account, today: date) -> tuple[int, str, str]:
    if request.card_reason not in policy.CARD_REASONS:
        return 3, "needs_info", "card_reason_unclear"
    changed = account.address_changed_on
    if changed is not None and (today - changed).days <= policy.ADDRESS_CHANGE_DAYS:
        return 2, "escalated", "card_address_changed"
    recent = [d for d in account.replaced_on if (today - d).days <= policy.REPLACEMENT_WINDOW_DAYS]
    if len(recent) >= policy.REPLACEMENTS_FOR_HUMAN:
        return 2, "escalated", "card_many_replacements"
    return 1, "approved", "card_ok"


def _limit_increase(request: Request, account: Account, today: date) -> tuple[int, str, str]:
    # Never approved or declined here: a human decides every limit increase.
    if request.requested_limit is None or request.requested_limit <= account.credit_limit:
        return 3, "needs_info", "limit_unclear"
    return 2, "escalated", "limit_human"


def _decision(
    tier: int, outcome: str | None, next_step: str, reason: str, risk: Risk | None = None
) -> Decision:
    message = OTP_MESSAGE if next_step == "ask_otp" else MESSAGES[reason]
    return Decision(tier, outcome, next_step, reason, message, policy.VERSION, risk)


def _is_valid(request: Request, account: Account, today: date, trust_tier: int) -> bool:
    """False if any value has the wrong type or can't be true."""

    def whole(value) -> bool:  # True and False count as numbers in Python, so shut them out
        return type(value) is int and value >= 0

    def past(value) -> bool:
        return type(value) is date and value <= today

    return (
        type(today) is date
        and whole(trust_tier)
        and trust_tier <= 3
        and request.intent in INTENTS
        and type(request.confidence) is float
        and math.isfinite(request.confidence)
        and 0 <= request.confidence <= 1
        and type(request.asked_before) is bool
        and type(request.otp_passed) is bool
        and (request.fee_id is None or whole(request.fee_id))
        and (request.card_reason is None or isinstance(request.card_reason, str))
        and (request.requested_limit is None or whole(request.requested_limit))
        and account.status in STATUSES
        and whole(account.credit_limit)
        and (account.address_changed_on is None or past(account.address_changed_on))
        and all(past(day) for day in account.replaced_on)
        and all(
            whole(fee.id)
            and whole(fee.amount)
            and fee.amount > 0
            and past(fee.charged_on)
            and (
                fee.refunded_on is None
                or (past(fee.refunded_on) and fee.refunded_on >= fee.charged_on)
            )
            for fee in account.fees
        )
        and len({fee.id for fee in account.fees}) == len(account.fees)
    )
