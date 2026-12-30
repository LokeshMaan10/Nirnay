"""Up to two extra questions for the person who decides. Nirnay itself never uses the answers.

They live in their own column, service_requests.extra, and not in "fields", where the decision
engine, the risk model and the queue get their input. The request is in the queue already when
the first question comes, so nothing is lost if the customer leaves.

{"questions": ["need", "income"], "answers": [{"text": "Travel"}], "open": true}
An answer with the text null was skipped.
"""

from datetime import date

from app.engine import Account, policy
from app.models import ServiceRequest

AT_MOST = 2
YES_NO = ("Yes", "No", "I'm not sure")
QUESTIONS = {
    "why_refund": (
        "Why should this fee be refunded?",
        (
            "It was charged by mistake",
            "I didn't know about this fee",
            "I paid on time",
            "Something else",
        ),
    ),
    "payments": ("Do you see payments that you didn't make?", YES_NO),
    "address": ("Did you change the address yourself?", YES_NO),
    "last_card": ("Did the last new card arrive?", YES_NO),
    "need": (
        "What do you need it for?",
        ("A big purchase", "Travel", "Everyday spending", "Something else"),
    ),
    "income": (
        "Has your income changed in the last year?",
        ("It went up", "It is the same", "It went down"),
    ),
}
SKIP = "Skip"
THANKS = "Thank you. A person from our team will look at your request."

# Here the customer had trouble or wants a person now, so Nirnay asks nothing more.
NOT_AFTER = ("bad_input", "trust_check", "two_requests", "otp_failed", "otp_expired")


def questions_for(request: ServiceRequest, account: Account, today: date) -> list[str]:
    """Which questions fit, at most two. None while it is unclear what the customer wants."""
    fields = request.fields
    if request.trust_tier >= 2 or request.reason in NOT_AFTER or len(fields["found"]) > 1:
        return []
    if request.confidence < policy.INTENT_THRESHOLD:
        return []
    fitting = []
    if request.intent == "fee_refund" and any(f.id == fields.get("fee_id") for f in account.fees):
        fitting = ["why_refund"]
    elif request.intent == "card_replacement" and (reason := fields.get("card_reason")):
        changed = account.address_changed_on
        new = [d for d in account.replaced_on if (today - d).days <= policy.REPLACEMENT_WINDOW_DAYS]
        if reason in ("stolen", "compromised"):
            fitting.append("payments")
        if changed and (today - changed).days <= policy.ADDRESS_CHANGE_DAYS:
            fitting.append("address")
        if len(new) >= policy.REPLACEMENTS_FOR_HUMAN:
            fitting.append("last_card")
    elif request.intent == "limit_increase" and fields.get("requested_limit"):
        fitting = ["need", "income"]
    return fitting[:AT_MOST]


def begin(request: ServiceRequest, questions: list[str]) -> str:
    """Save the questions. Returns the first message."""
    request.extra = {"questions": questions, "answers": [], "open": True}
    number = "One quick question" if len(questions) == 1 else "Two quick questions"
    return f"A person will decide this. {number} will help them. {QUESTIONS[questions[0]][0]}"


def current(request: ServiceRequest) -> str | None:
    """The question that is open now."""
    extra = request.extra
    return extra["questions"][len(extra["answers"])] if extra and extra["open"] else None


def answer(request: ServiceRequest, text: str | None, own_words: bool, stop: bool = False) -> str:
    """Save an answer; None means skipped. Returns the next question or a thank you."""
    extra = request.extra
    answers = [*extra["answers"], {"text": text, "own_words": own_words}]
    more = len(answers) < len(extra["questions"]) and not stop
    request.extra = {**extra, "answers": answers, "open": more}
    return QUESTIONS[extra["questions"][len(answers)]][0] if more else THANKS


def end(request: ServiceRequest) -> None:
    """The person has it now, or the customer wants something else."""
    if current(request):
        request.extra = {**request.extra, "open": False}


def value(request: ServiceRequest, choice: int | str) -> str:
    """What a button sends. It names the question, so an old button fits nothing else."""
    return f"{request.id}:{current(request)}:{choice}"


def choice_of(request: ServiceRequest, pressed: str) -> str | None:
    """The label of a button that is shown right now, or None."""
    labels = {value(request, "skip"): SKIP}
    for i, label in enumerate(QUESTIONS[current(request)][1]):
        labels[value(request, i)] = label
    return labels.get(pressed)
