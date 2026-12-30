"""Decide what happens with one request.

1. The policy rules give a tier and an outcome.
2. The trust check gives a tier too. The stricter (higher) of the two counts.
3. Tier 0 needs the customer's yes before money moves, tier 1 needs the OTP.
   At tier 2 and 3 a human takes over.
"""

import math
from datetime import date

from app.engine import policy
from app.engine.types import NO_SUCH_FEE, Account, Decision, Fee, Request, Risk
from app.money import indian

INTENTS = ("fee_refund", "card_replacement", "limit_increase", "other")
STATUSES = ("active", "frozen", "fraud_review")
QUESTIONS = ("guess", "intent", "fee", "card_reason", "limit")

# The three things Nirnay can do, as they are called in a question.
NAMES = {
    "fee_refund": "a fee refund",
    "card_replacement": "a new card",
    "limit_increase": "a higher credit limit",
}

HUMAN = "A person from our team will look at your request."
# If the words of a second request were missed, the customer can still notice it here.
ONLY_THIS = "I will only do this one thing."
WRITE_AGAIN = "If you need something else, please write again."
ASK_HUMAN = "If you disagree, you can ask a person to look at it."
WHAT = "Is this about a fee refund, a new card or a higher credit limit?"

# Questions: reason -> what is asked for, and the text. Each thing is asked only once.
ASK = {
    "request_guessed": ("guess", "Do you want {request}?"),
    "request_conflict": ("intent", f"I want to get this right. {WHAT}"),
    "intent_unclear": ("intent", f"I'm not sure what you need. {WHAT}"),
    "other_request": ("intent", f"I can help with three things. {WHAT}"),
    "fee_unclear": ("fee", "Which fee do you mean?"),
    "fee_not_found": ("fee", "I can't find that fee on your account. Which fee do you mean?"),
    "card_reason_unclear": ("card_reason", "What happened to your card?"),
    "limit_unclear": (
        "limit",
        "Which credit limit would you like in total? It must be above your current one.",
    ),
}
# There is nothing to choose, so asking which fee would have no answer.
NO_FEES = "I can't see any fee on your card. If you think there is one, you can talk to a person."
DECLINE = {
    "fee_already_refunded": "This fee has already been refunded.",
    "fee_too_old": f"This fee is more than {policy.FEE_MAX_AGE_DAYS} days old, "
    "so I can't refund it.",
    "fee_recent_refund": "You already had a fee refunded in the last 12 months, "
    "so I can't refund another one.",
}
# Everything else a human decides.
TO_HUMAN = (
    "bad_input",
    "trust_check",
    "account_blocked",
    "two_requests",
    "fee_large",
    "card_compromised",
    "card_address_changed",
    "card_many_replacements",
    "limit_human",
)


def decide(
    request: Request, account: Account, today: date, trust_tier: int = 0, risk: Risk | None = None
) -> Decision:
    try:
        valid = _is_valid(request, account, today, trust_tier)
    except (AttributeError, TypeError, ValueError):
        valid = False
    if not valid:
        # Unknown or impossible input is never acted on.
        return _decision(3, "escalated", "human", "bad_input", HUMAN)

    policy_tier, outcome, reason = _policy(request, account, today)
    if outcome == "needs_info" and ASK[reason][0] in request.asked:
        outcome = "escalated"  # never ask for the same thing twice
    if trust_tier >= 2 and outcome != "escalated":
        outcome, reason = "escalated", "trust_check"
    tier = max(policy_tier, trust_tier)

    if outcome == "escalated":
        # The risk is only passed on to the reviewer. No rule reads it.
        shown_risk = risk if request.intent == "limit_increase" else None
        text = _several(request.found) if reason == "two_requests" else HUMAN
        return _decision(tier, outcome, "human", reason, text, risk=shown_risk)
    if outcome == "needs_info":
        thing, question = ASK[reason]
        guess = _likely(request) if thing == "guess" else None
        if guess:
            question = question.format(request=NAMES[guess])
        if thing == "fee" and not account.fees:
            question = NO_FEES
        return _decision(
            tier, outcome, "ask_customer", reason, question, asks_for=thing, guess=guess
        )
    if tier == 1 and not request.otp_passed:
        text = f"To {action(request, account)}, please enter the code we sent you. {ONLY_THIS}"
        return _decision(tier, None, "ask_otp", reason, text)
    if outcome == "declined":
        return _decision(tier, outcome, "act", reason, f"{DECLINE[reason]} {ASK_HUMAN}")
    if tier == 0 and not request.confirmed:
        what = action(request, account)
        return _decision(tier, None, "confirm", reason, f"{what[0].upper()}{what[1:]}? {ONLY_THIS}")
    return _decision(tier, outcome, "act", reason, done(request, account))


def action(request: Request, account: Account) -> str:
    """What would be done, in words. Used in the question, so the customer knows."""
    if request.intent == "fee_refund":
        return f"refund the {_fee_text(_find(request, account))}"
    return f"send you a new card because yours was {request.card_reason}"


def done(request: Request, account: Account) -> str:
    if request.intent == "fee_refund":
        return f"Done. The {_fee_text(_find(request, account))} has been refunded. {WRITE_AGAIN}"
    return f"Done. A new card is on its way to the address on your account. {WRITE_AGAIN}"


def _likely(request: Request) -> str | None:
    """The one request to ask about. The customer's words count more than an unsure model."""
    if request.found:
        return request.found[0]  # with two or more, a human has it already
    return request.intent if request.intent != "other" else None


def _several(found: tuple[str, ...]) -> str:
    names = [NAMES[name] for name in found]
    them = "both" if len(names) == 2 else "all of them"
    return (
        f"You asked for {', '.join(names[:-1])} and {names[-1]}. "
        f"A person from our team will look at {them}."
    )


def _find(request: Request, account: Account) -> Fee | None:
    return next((fee for fee in account.fees if fee.id == request.fee_id), None)


def _fee_text(fee: Fee) -> str:
    return f"{fee.kind} of {indian(fee.amount)} rupees"


def _policy(request: Request, account: Account, today: date) -> tuple[int, str, str]:
    """The policy for this card: tier, outcome, reason."""
    tier, outcome, reason = _rules(request, account, today)
    if account.status == "active":
        return tier, outcome, reason
    # Not active: whatever the rules say, the only two results left are a question about
    # something that is missing, and a person.
    if outcome == "needs_info" and ASK[reason][0] not in request.asked:
        return 3, "needs_info", reason
    return 3, "escalated", "two_requests" if reason == "two_requests" else "account_blocked"


def _rules(request: Request, account: Account, today: date) -> tuple[int, str, str]:
    """The table from the policy for an active card. The first rule that fits counts."""
    if len(request.found) >= policy.REQUESTS_FOR_HUMAN:
        return 2, "escalated", "two_requests"
    if request.intent == "other" or request.confidence < policy.INTENT_THRESHOLD:
        if _likely(request) and "guess" not in request.asked:
            return 3, "needs_info", "request_guessed"
        return 3, "needs_info", "other_request" if request.intent == "other" else "intent_unclear"
    if request.found and request.found[0] != request.intent:
        return 3, "needs_info", "request_conflict"  # the model is sure, but the words disagree
    rules = {
        "fee_refund": _fee_refund,
        "card_replacement": _card_replacement,
        "limit_increase": _limit_increase,
    }
    return rules[request.intent](request, account, today)


def _fee_refund(request: Request, account: Account, today: date) -> tuple[int, str, str]:
    if request.fee_id is None:
        return 3, "needs_info", "fee_unclear"
    fee = _find(request, account)
    if fee is None:
        return 3, "needs_info", "fee_not_found"
    if fee.refunded_on is not None:
        return 0, "declined", "fee_already_refunded"
    if (today - fee.charged_on).days > policy.FEE_MAX_AGE_DAYS:
        return 0, "declined", "fee_too_old"
    refunds = [f.refunded_on for f in account.fees if f.refunded_on is not None]
    if any((today - day).days <= policy.FEE_REFUND_WAIT_DAYS for day in refunds):
        return 0, "declined", "fee_recent_refund"
    if fee.amount <= policy.FEE_AUTOMATIC_UP_TO:
        return 0, "approved", "fee_small"
    if fee.amount <= policy.FEE_OTP_UP_TO:
        return 1, "approved", "fee_medium"
    return 2, "escalated", "fee_large"


def _card_replacement(request: Request, account: Account, today: date) -> tuple[int, str, str]:
    if request.card_reason in policy.CARD_REASONS_FOR_HUMAN:
        return 2, "escalated", "card_compromised"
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
    tier: int,
    outcome: str | None,
    next_step: str,
    reason: str,
    message: str,
    asks_for: str | None = None,
    guess: str | None = None,
    risk: Risk | None = None,
) -> Decision:
    return Decision(
        tier, outcome, next_step, reason, message, policy.VERSION, asks_for, guess, risk
    )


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
        and type(request.asked) is tuple
        and all(thing in QUESTIONS for thing in request.asked)
        and type(request.found) is tuple
        and all(name in NAMES for name in request.found)
        and len(set(request.found)) == len(request.found)
        and type(request.confirmed) is bool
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
            and fee.id != NO_SUCH_FEE
            and isinstance(fee.kind, str)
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
