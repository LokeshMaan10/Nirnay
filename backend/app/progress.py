"""How far the newest request is, for the line on the customer page.

It only reads what is saved with the request. The page draws the steps and guesses nothing.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine import NO_SUCH_FEE, Account, policy
from app.engine.decide import ASK
from app.models import AuditLog, Message, ServiceRequest
from app.schemas import EndingView, StepView

# done has a tick; now is where it stands; todo comes later; missed was never finished;
# ended is an end without a tick (refused, stopped or closed).
UNDERSTOOD, RULES = "Understood", "Rules checked"


def understood(request: ServiceRequest) -> bool:
    """It is clear what the customer wants. The same conditions as in the decision engine."""
    if "intent" in request.fields.get("by_person", {}):
        return True
    found = request.fields["found"]
    if len(found) >= policy.REQUESTS_FOR_HUMAN:
        return True
    sure = request.intent != "other" and request.confidence >= policy.INTENT_THRESHOLD
    return sure and (not found or found[0] == request.intent)


def missing(request: ServiceRequest, account: Account) -> str | None:
    """What a person still has to fill in before they can approve or decline, one at a time."""
    fields = request.fields
    if request.waiting_for != "human" or request.reason == "two_requests":
        return None
    if not understood(request):
        return "intent"
    if request.intent == "fee_refund" and all(f.id != fields.get("fee_id") for f in account.fees):
        return "fee" if account.fees else None  # without any fee there is nothing to choose
    if request.intent == "card_replacement" and not fields.get("card_reason"):
        return "card_reason"
    if request.intent == "limit_increase" and not fields.get("requested_limit"):
        return "limit"
    return None


def _rules_checked(request: ServiceRequest) -> bool:
    """The rules gave a result. While a detail is missing, they can't."""
    if request.fields.get("by_person", {}).keys() - {"intent"}:
        return True  # a person has filled in the last missing detail
    if request.reason == "customer_asked_person":
        # Only a refused fee refund had its result before. Otherwise a question was open.
        fee = request.intent == "fee_refund" and request.fields.get("fee_id")
        return bool(fee) and understood(request)
    if request.reason == "person_took_over":  # in the middle of a question, a yes or a code
        name = {"fee_refund": "fee_id", "card_replacement": "card_reason"}
        detail = request.fields.get(name.get(request.intent, "requested_limit"))
        return understood(request) and detail not in (None, NO_SUCH_FEE)
    if request.reason == "account_blocked":
        return understood(request)  # one question may have been in vain
    return request.reason not in ASK


def steps(request: ServiceRequest | None) -> list[StepView]:
    if request is None:
        return []
    waiting, outcome = request.waiting_for, request.outcome
    by_person = waiting == "human" or request.review_note is not None

    def step(label: str, state: str) -> StepView:
        return StepView(label=label, state=state)

    if waiting is not None and not by_person:
        your = "Your code" if waiting == "otp" else "Your OK"
        place = {"guess": 0, "intent": 0, "confirm": 2, "otp": 2}.get(waiting, 1)
        return [
            step(label, "done" if i < place else "now" if i == place else "todo")
            for i, label in enumerate((UNDERSTOOD, RULES, your, "Done"))
        ]

    first = [
        step(UNDERSTOOD, "done" if understood(request) else "missed"),
        step(RULES, "done" if _rules_checked(request) else "missed"),
    ]
    if waiting == "human":
        return [*first, step("With a person", "now")]
    if by_person:
        last = {
            "approved": step("Decided", "done"),
            "declined": step("Refused by a person", "ended"),
        }.get(outcome, step("Closed by a person", "ended"))
        return [*first, step("With a person", "done"), last]
    if outcome == "approved":
        your = "Your code" if request.tier == 1 else "Your OK"
        return [*first, step(your, "done"), step("Done", "done")]
    if outcome == "declined":
        return [*first, step("Refused", "ended")]
    return [*first, step("Stopped by you", "ended")]


def ending(
    db: Session, conversation_id: uuid.UUID, request: ServiceRequest | None
) -> EndingView | None:
    """The end of the newest request: its own message, also when another request got news later."""
    if request is None or request.waiting_for is not None:
        return None
    # The message and the last audit row are saved together, so they have the same time.
    ended_at = (
        select(AuditLog.created_at)
        .where(AuditLog.request_id == request.id, AuditLog.outcome == request.outcome)
        .order_by(AuditLog.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    text = db.scalar(
        select(Message.text)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == "assistant",
            Message.created_at == ended_at,
            Message.text != "Nirnay is back. You can write a new request.",
        )
        .order_by(Message.id.desc())
        .limit(1)
    )
    if text is None:
        return None
    titles = {"approved": "Done", "declined": "Refused", "closed": "Closed"}
    return EndingView(title=titles.get(request.outcome, "Stopped"), text=text)
