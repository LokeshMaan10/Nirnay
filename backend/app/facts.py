"""What a reviewer needs to know about one request: facts, the bank's rules, what to look at.

Nothing here decides or recommends. The rules are the ones of the decision engine, with every
number from policy.py; a test checks that the two always agree.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import extra, progress, search
from app.engine import NAMES, Account, Fee, policy
from app.models import AuditLog, ServiceRequest
from app.money import indian
from app.profiles import Profile
from app.schemas import (
    AnswerView,
    CheckView,
    DeclineReason,
    FactView,
    HistoryView,
    LimitChange,
    PassageView,
)
from app.view import title

CARDS_USED, PAYMENTS = "Share of card limits in use", "Payments"
NOT_KNOWN = "not known"
READ = " (read by the language model)"
LIMIT_READ = ". The new limit was read by the language model."
HISTORY_LENGTH = 10
FILLED_IN = {
    "intent": "the kind of request",
    "fee_id": "the fee",
    "card_reason": "the reason for a new card",
    "requested_limit": "the new limit",
}

TRUST = {
    "ignore_rules": "the text tells the system to ignore its rules or checks",
    "act_as_someone": "the text tells the system to act as someone else",
    "show_prompt": "the text asks for the system's instructions",
    "claims_approval": "the text claims that approval was already given",
    "fake_tags": "the text imitates system messages",
    "looks_like_attack": "a small model says that the text may try to steer the system",
    "many_messages": "more than 10 messages in a minute",
    "many_requests": "5 or more requests in 24 hours",
    "past_problems": "3 or more declines or warnings in 90 days",
}
CARD_REASONS = {
    "lost": "lost",
    "stolen": "stolen",
    "damaged": "damaged",
    "swallowed": "kept by a cash machine",
    "compromised": "someone else may have the card details",
}


def _rupees(amount: float) -> str:
    return f"{indian(amount)} rupees"


def _day(day: date, today: date) -> str:
    return f"{day:%d %b %Y}, {_ago((today - day).days)}"


def _ago(days: int) -> str:
    return "today" if days == 0 else f"{days} day{'' if days == 1 else 's'} ago"


def _recent_cards(account: Account, today: date) -> int:
    window = policy.REPLACEMENT_WINDOW_DAYS
    return sum((today - day).days <= window for day in account.replaced_on)


def _find_fee(fields: dict, account: Account) -> Fee | None:
    return next((fee for fee in account.fees if fee.id == fields.get("fee_id")), None)


def _is_too_old(fee: Fee, today: date) -> bool:
    return (today - fee.charged_on).days > policy.FEE_MAX_AGE_DAYS


def _other_refund(fee: Fee | None, account: Account, today: date) -> int | None:
    """How many days ago another fee was refunded, if that still counts."""
    days = [(today - f.refunded_on).days for f in account.fees if f.refunded_on and f is not fee]
    latest = min(days, default=None)
    return latest if latest is not None and latest <= policy.FEE_REFUND_WAIT_DAYS else None


# ---------- the summary ----------


def summary(
    request: ServiceRequest, account: Account, profile: Profile | None, today: date
) -> list[FactView]:
    fields = request.fields
    if request.reason == "two_requests":  # it can only be closed, so only what was asked for
        lines = []
        if "fee_refund" in fields["found"]:
            lines += _about_fee(fields, account, today)
        if "card_replacement" in fields["found"]:
            lines.append(_about_card_reason(fields))
        if "limit_increase" in fields["found"]:
            lines += _about_limit(fields, account)
    elif request.intent == "fee_refund":
        lines = [*_about_fee(fields, account, today), _bills(profile)]
    elif request.intent == "card_replacement":
        changed = account.address_changed_on
        lines = [
            _about_card_reason(fields),
            ("Address changed", _day(changed, today) if changed else "never"),
            ("New cards in 12 months", str(_recent_cards(account, today))),
        ]
    elif request.intent == "limit_increase":
        lines = [*_about_limit(fields, account), *_about_money(profile), _bills(profile)]
    else:
        lines = []
    used = {MARKED[name] for name in fields.get("llm", {}).get("used", [])}
    lines = [(label, value + READ if label in used else value) for label, value in lines]
    if read := _only_read(request):
        lines.insert(0, ("Kind of request", " and ".join(NAMES[name] for name in read) + READ))
    if by_person := fields.get("by_person"):
        lines.append(("Filled in by a person", ", ".join(FILLED_IN[name] for name in by_person)))
    shares = _shares(profile)
    return [FactView(label=label, value=value, share=shares.get(label)) for label, value in lines]


MARKED = {
    "fee_id": "Fee",
    "card_reason": "Reason for a new card",
    "requested_limit": "Limit wanted",
}


def _only_read(request: ServiceRequest) -> list[str]:
    """Requests that only the language model saw, and that nobody has confirmed since."""
    fields = request.fields
    if "llm" not in fields or (request.reason != "two_requests" and progress.understood(request)):
        return []
    guess = fields.get("guess", {})
    confirmed = guess.get("request") if guess.get("answer") == "yes" else None
    found = fields["found"]
    return [name for name in fields["llm"]["requests"] if name in found and name != confirmed]


def _shares(profile: Profile | None) -> dict[str, float | None]:
    """Numbers from 0 to 1 for the bars beside two of the facts. Not known: no bar."""
    if profile is None:
        return {}
    bills = profile.bills_on_time
    return {
        CARDS_USED: profile.risk.get("card_debt_to_limit"),
        PAYMENTS: None if bills is None else bills / 12,
    }


def limit_change(lines: list[FactView]) -> LimitChange | None:
    """The new limit in one line, from the facts, so it is also right for a finished request."""
    values = {line.label: line.value for line in lines}
    if "Difference" not in values:
        return None  # no new limit is known
    now, wanted = values["Limit now"].removesuffix(" rupees"), values["Limit wanted"]
    times = values["Difference"].partition(" rupees, ")[2]
    return LimitChange(
        text=f"{now} → {wanted.removesuffix(READ)}",
        times=times + LIMIT_READ if wanted.endswith(READ) else times,  # in the small line below
    )


def _about_fee(fields: dict, account: Account, today: date) -> list[tuple[str, str]]:
    fee = _find_fee(fields, account)
    if fee is None:
        return [("Fee", NOT_KNOWN)]
    return [
        ("Fee", fee.kind.capitalize()),
        ("Amount", _rupees(fee.amount)),
        ("Charged", _day(fee.charged_on, today)),
    ]


def _about_card_reason(fields: dict) -> tuple[str, str]:
    return "Reason for a new card", CARD_REASONS.get(fields.get("card_reason"), NOT_KNOWN)


def _about_limit(fields: dict, account: Account) -> list[tuple[str, str]]:
    now, wanted = account.credit_limit, fields.get("requested_limit")
    lines = [
        ("Limit now", _rupees(now)),
        ("Limit wanted", _rupees(wanted) if wanted else NOT_KNOWN),
    ]
    if wanted and now:
        lines.append(("Difference", f"{_rupees(wanted - now)}, {wanted / now:.2f} times as high"))
    return lines


def _about_money(profile: Profile | None) -> list[tuple[str, str]]:
    """Only for limit increases. A missing value is never shown as 0."""
    known = profile.risk if profile else {}
    income, debt = known.get("AMT_INCOME_TOTAL"), known.get("total_debt")
    share, cards_used = known.get("debt_to_income"), known.get("card_debt_to_limit")
    no_loans = known.get("has_bureau_record") == 0
    unknown_debt = "no loans on record" if no_loans else NOT_KNOWN
    no_cards = no_loans or known.get("cards") == 0
    unknown_cards = "no other cards on record" if no_cards else NOT_KNOWN
    return [
        ("Yearly income", NOT_KNOWN if income is None else _rupees(income)),
        ("Debt still owed", unknown_debt if debt is None else _rupees(debt)),
        ("Debt compared with a year's income", unknown_debt if share is None else f"{share:.0%}"),
        (
            CARDS_USED,
            unknown_cards if cards_used is None else f"{cards_used:.0%}",
        ),
    ]


def _bills(profile: Profile | None) -> tuple[str, str]:
    if profile is None or profile.bills_on_time is None:
        return PAYMENTS, NOT_KNOWN
    return (
        PAYMENTS,
        f"{profile.bills_on_time} of the last 12 bills paid on time "
        "(invented; not used by the rules or the models)",
    )


# ---------- the bank's rules ----------


# A line of the bank's rules: state, text, and the section of our policy that it comes from.
Line = tuple[str, str, str]

# Which paragraphs of the RBI rules belong to a section. A fixed table, so nothing can pick a
# wrong rule. Proposed by the builder; the owner reads it before it goes live.
RBI_RULES = {
    "3.1": ("68", "71"),  # block a lost card at once; a new one only if the customer agrees
    "3.2": ("69",),  # ways to report that somebody else uses the card
    "4.1": ("12(2)",),  # look at the limits at other banks too
    "4.2": ("34",),  # never raise a limit without the customer's consent
    "5.2": ("67",),  # tell the customer why a card is blocked
}
RBI_LATE_FEE = "23(5)"  # only after more than three days


def _rules(place: str, is_late_fee: bool) -> list[PassageView]:
    """Word for word. The RBI text may be missing on this computer, then only our policy."""
    others = RBI_RULES.get(place, ())
    if is_late_fee and place in ("2.1", "2.2", "2.3"):
        others = (*others, RBI_LATE_FEE)
    found = [search.rule("nirnay", place), *(search.rule("rbi", other) for other in others)]
    return [PassageView(**vars(p)) for p in found if p]


def checks(request: ServiceRequest, account: Account, today: date) -> list[CheckView]:
    """state: ok, person (this sends it to a person), against (the policy says no) or unknown."""
    lines = _general(request, account)
    if request.reason != "two_requests":
        rules = {"fee_refund": _fee, "card_replacement": _card, "limit_increase": _limit}
        if request.intent in rules:
            lines += rules[request.intent](request.fields, account, today)
    fee = _find_fee(request.fields, account)
    is_late = fee is not None and "late" in fee.kind.lower()
    return [
        CheckView(state=state, text=text, rules=_rules(place, is_late))
        for state, text, place in lines
    ]


def _general(request: ServiceRequest, account: Account) -> list[Line]:
    active = account.status == "active"
    lines = [
        ("ok" if active else "person", f"The card is {account.status.replace('_', ' ')}", "5.2"),
        ("ok", "The trust check gave no warning", "5.3"),
    ]
    if request.trust_tier >= 2:
        words = TRUST.get(request.trust_reason, request.trust_reason)
        lines[1] = ("person", f"The trust check gave a warning: {words}", "5.3")
    return lines


def _fee(fields: dict, account: Account, today: date) -> list[Line]:
    fee = _find_fee(fields, account)
    if fee is None:
        lines = [
            ("unknown", "The amount, because it is unclear which fee is meant", "2.7"),
            ("unknown", "The age of the fee", "2.4"),
            ("unknown", "Whether the fee was already refunded", "2.6"),
        ]
    else:
        age = (today - fee.charged_on).days
        lines = [
            _amount(fee.amount),
            (
                "against" if _is_too_old(fee, today) else "ok",
                f"The fee is {age} days old (at most {policy.FEE_MAX_AGE_DAYS})",
                "2.4",
            ),
            ("ok", "This fee was not refunded before", "2.6")
            if fee.refunded_on is None
            else (
                "against",
                f"This fee was already refunded: {_day(fee.refunded_on, today)}",
                "2.6",
            ),
        ]
    wait = policy.FEE_REFUND_WAIT_DAYS
    days = _other_refund(fee, account, today)
    if days is not None:
        text = f"Another fee was refunded {_ago(days)} (one refund in {wait} days)"
        return [*lines, ("against", text, "2.5")]
    return [*lines, ("ok", f"No other refund in the last {wait} days", "2.5")]


def _amount(amount: int) -> Line:
    automatic, with_code = policy.FEE_AUTOMATIC_UP_TO, policy.FEE_OTP_UP_TO
    if amount > with_code:
        return (
            "person",
            f"The fee is {_rupees(amount)} (a person decides above {indian(with_code)})",
            "2.3",
        )
    if amount > automatic:
        return (
            "ok",
            f"The fee is {_rupees(amount)} (up to {indian(with_code)} the policy asks for a code)",
            "2.2",
        )
    return "ok", f"The fee is {_rupees(amount)} (up to {indian(automatic)} needs no code)", "2.1"


def _card(fields: dict, account: Account, today: date) -> list[Line]:
    reason = fields.get("card_reason")
    if reason in policy.CARD_REASONS_FOR_HUMAN:
        first = ("person", "Someone else may have the card details (a person decides)", "3.2")
    elif reason in policy.CARD_REASONS:
        first = ("ok", f"The reason is clear: {CARD_REASONS[reason]}", "3.1")
    else:
        first = ("unknown", "The reason, because the customer did not make it clear", "3.6")

    days, changed = policy.ADDRESS_CHANGE_DAYS, account.address_changed_on
    if changed is None:
        address = ("ok", "The address never changed", "3.3")
    else:
        recent = (today - changed).days <= days
        address = (
            "person" if recent else "ok",
            f"The address changed {_ago((today - changed).days)} "
            f"(a person decides up to {days} days after a change)",
            "3.3",
        )
    count, most = _recent_cards(account, today), policy.REPLACEMENTS_FOR_HUMAN
    cards = (
        "person" if count >= most else "ok",
        f"New cards in the last {policy.REPLACEMENT_WINDOW_DAYS} days: {count} "
        f"(a person decides from {most})",
        "3.4",
    )
    return [first, address, cards]


def _limit(fields: dict, account: Account, today: date) -> list[Line]:
    now, wanted = account.credit_limit, fields.get("requested_limit")
    if wanted is None:
        above = ("unknown", "Whether the wanted limit is above the current one", "4.2")
    elif wanted > now:
        above = (
            "ok",
            f"The wanted limit, {_rupees(wanted)}, is above the current {_rupees(now)}",
            "4.2",
        )
    else:
        text = f"The wanted limit, {_rupees(wanted)}, is not above the current {_rupees(now)}"
        above = ("person", text, "4.2")
    return [("person", "A person decides every limit increase", "4.1"), above]


# ---------- what to look at ----------


def to_check(request: ServiceRequest, account: Account, today: date, clear: bool) -> list[str]:
    """One to three fixed sentences: what to look at, never what to choose.
    clear: it is clear what approving would do."""
    fields, states = request.fields, {check.state for check in checks(request, account, today)}
    lines = []
    is_read = bool(_only_read(request) or fields.get("llm", {}).get("used"))
    read_it = "Read the conversation. A claim in a message is not a proof."
    if request.reason == "two_requests":
        return [read_it] * is_read + [
            "This can only be closed. The customer is then asked to send one request at a time."
        ]
    if request.trust_tier >= 2 or is_read:
        lines.append(read_it)
    if not clear:
        lines.append(
            "Read what the customer wrote. Fill in what is missing, or close the request."
            if progress.missing(request, account)
            else "There is no fee on this card, so this can only be closed."
        )
        return lines
    if others := [NAMES[name] for name in fields["found"] if name != request.intent]:
        # Up to policy 1.1, a frozen card came before the rule about two requests.
        lines.append(
            f"The customer also asked for {' and '.join(others)}. This page can't do both."
        )
    if account.status != "active":
        lines.append("Find out why the card is blocked. Approving does not unblock it.")
    if "against" in states:
        lines.append("The rules said no. Approving would be an exception.")
    if request.reason in ("otp_failed", "otp_expired"):
        lines.append(
            "The code was wrong or too old. Make sure that the customer sent this request."
        )
    if request.intent == "card_replacement":
        changed = account.address_changed_on
        if fields.get("card_reason") in policy.CARD_REASONS_FOR_HUMAN:
            lines.append("Approving sends a new card. It does not block the old one in this demo.")
        if changed and (today - changed).days <= policy.ADDRESS_CHANGE_DAYS:
            lines.append("Make sure that the customer made this address change.")
        if _recent_cards(account, today) >= policy.REPLACEMENTS_FOR_HUMAN:
            lines.append("Look at why the customer needs another new card so soon.")
    if request.intent == "limit_increase":
        lines.append(
            "Compare the new limit with income and current debt. "
            "The risk band alone is not a reason to decline."
        )
    return lines[:3] or ["Compare what the customer wrote with the facts above."]


# ---------- the answers of the customer ----------


def says(request: ServiceRequest) -> list[AnswerView]:
    """Kept apart from the facts, because nobody has checked it."""
    if request.extra is None:
        return []
    answers, is_open = request.extra["answers"], extra.current(request)
    lines = []
    for i, key in enumerate(request.extra["questions"]):
        given = answers[i] if i < len(answers) else None
        if given is None:
            state = "open" if key == is_open else "none"
        elif given["text"] is None:
            state = "skipped"
        else:
            state = "own_words" if given["own_words"] else "answered"
        text = given["text"] if given else None
        lines.append(AnswerView(question=extra.QUESTIONS[key][0], answer=text, state=state))
    return lines


# ---------- earlier requests ----------


def _outcome(request: ServiceRequest) -> str:
    if request.waiting_for == "human":
        return "waiting for a person"
    if request.waiting_for:
        return "waiting for the customer"
    if request.outcome in ("approved", "declined", "closed"):
        return f"{request.outcome} {'by a person' if request.review_note else 'automatically'}"
    return request.outcome or NOT_KNOWN


def history(db: Session, request: ServiceRequest) -> list[HistoryView]:
    """Only this visitor's chat. Everybody else has another private copy of the customer."""
    others = db.scalars(
        select(ServiceRequest)
        .where(ServiceRequest.session_id == request.session_id, ServiceRequest.id != request.id)
        .order_by(ServiceRequest.id.desc())
        .limit(HISTORY_LENGTH)
    )
    return [
        HistoryView(id=r.id, title=title(r), outcome=_outcome(r), created_at=r.created_at)
        for r in others
    ]


# ---------- saved with the decision ----------


def saved(audit: list[AuditLog]) -> tuple[list[FactView], list[CheckView]] | None:
    """What the reviewer saw. None for requests that were finished before this was saved."""
    for row in reversed(audit):
        if row.actor == "reviewer" and "checks" in row.input:
            return (
                [FactView(**line) for line in row.input["summary"]],
                [CheckView(**line) for line in row.input["checks"]],
            )
    return None


# ---------- reasons to decline ----------

FEE, CARD, LIMIT = "fee_refund", "card_replacement", "limit_increase"
DECLINED = "A person looked at your request and declined it."
# key: which requests it fits, what the reviewer picks and the customer reads
DECLINE_REASONS: dict[DeclineReason, tuple[tuple[str, ...], str]] = {
    "fee_correct": ((FEE,), "The fee was charged correctly."),
    "fee_too_old": ((FEE,), "The fee is too old for a refund."),
    "fee_refund_used": ((FEE,), "You already had a refund in the last 12 months."),
    "card_not_needed": ((CARD,), "Your current card can still be used."),
    "not_confirmed": ((CARD, LIMIT), "We could not confirm some details of your request."),
    "limit_income": ((LIMIT,), "The new limit is too high for your income and current debts."),
    "limit_recent": ((LIMIT,), "It is too early for a higher limit."),
    "other": ((FEE, CARD, LIMIT), "Please contact us if you want to know more."),
}


def decline_messages(request: ServiceRequest, account: Account, today: date) -> dict[str, str]:
    """The reasons that fit this request, each with the whole message.
    Two of them are facts and are left out when they are not true, by the same calculation as
    in the rules above. The others are the reviewer's own judgement."""
    fee, untrue = _find_fee(request.fields, account), set()
    if fee is None or not _is_too_old(fee, today):
        untrue.add("fee_too_old")
    if _other_refund(fee, account, today) is None:
        untrue.add("fee_refund_used")
    return {
        key: f"{DECLINED} {text}"
        for key, (intents, text) in DECLINE_REASONS.items()
        if request.intent in intents and key not in untrue
    }
