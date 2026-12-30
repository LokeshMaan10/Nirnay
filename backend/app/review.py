"""The human side: sign in, the queue, and what a reviewer can do with a request."""

import hashlib
import hmac
import time
import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import custom, extra, extract, facts, progress, service
from app.config import get_settings
from app.engine import Account
from app.models import AuditLog, Card, Customer, DemoSession, Message, ServiceRequest
from app.money import indian, rewrite
from app.schemas import (
    AuditView,
    CardView,
    DeclineView,
    FeeView,
    MessageView,
    MissingView,
    OptionView,
    QueueItem,
    ReviewDetail,
    Stats,
)
from app.view import title

TOKEN_SECONDS = 8 * 3600
SUPPORT_LINE = "Decision support only. This band must not be the only reason to decline."

# Why a request came to a human, in words.
WHY = {
    "account_blocked": "The card is frozen or under fraud review.",
    "bad_input": "The system could not read the request or the account.",
    "card_address_changed": "The address changed in the last 30 days.",
    "card_compromised": "Someone else may have the card details.",
    "card_many_replacements": "There were 2 or more new cards in the last 12 months.",
    "card_reason_unclear": "It is still unclear why a new card is needed, after asking once.",
    "customer_asked_person": "The customer asked for a person.",
    "fee_large": "The fee is above 2,000 rupees.",
    "fee_not_found": "The fee the customer means is not on the account.",
    "fee_unclear": "It is still unclear which fee is meant, after asking once.",
    "intent_unclear": "It is still unclear what the customer wants, after asking once.",
    "limit_human": "A person decides every limit increase.",
    "limit_unclear": "It is still unclear which limit is wanted, after asking once.",
    "other_request": "The request is not about a fee, a new card or a limit.",
    "otp_expired": "The one-time code was too old.",
    "otp_failed": "The one-time code was wrong three times.",
    "person_took_over": "A person took over the chat before Nirnay had finished.",
    "request_conflict": "The customer's words and the intent model did not agree.",
    "request_guessed": "It is not certain what the customer wants.",
    "two_requests": "The customer asked for more than one thing.",
    "trust_check": "The trust check stopped it.",
}


# ---------- signing in ----------


def is_on() -> bool:
    settings = get_settings()
    return bool(settings.reviewer_password.strip() and settings.session_secret.strip())


def is_password(password: str) -> bool:
    right = get_settings().reviewer_password
    return hmac.compare_digest(password.encode(), right.encode())


def _signature(expires: str) -> str:
    key = get_settings().session_secret.encode()
    return hmac.new(key, f"reviewer:{expires}".encode(), hashlib.sha256).hexdigest()


def make_token() -> str:
    """The end time and a signature. Without the secret nobody can make or extend one."""
    expires = str(int(time.time()) + TOKEN_SECONDS)
    return f"{expires}.{_signature(expires)}"


def is_token(token: str) -> bool:
    expires, _, signature = token.partition(".")
    if not hmac.compare_digest(signature.encode(), _signature(expires).encode()):
        return False
    return int(expires) > time.time()  # only reached for a number that we signed


# ---------- the queue ----------


def _priority(request: ServiceRequest) -> tuple[int, int]:
    """Compromised cards, then limit increases with band High, then the rest, oldest first."""
    if request.fields.get("card_reason") == "compromised":
        return 0, request.id
    if request.intent == "limit_increase" and (request.risk or {}).get("band") == "High":
        return 1, request.id
    return 2, request.id


def queue(db: Session) -> list[QueueItem]:
    is_waiting = ServiceRequest.waiting_for == "human"
    waiting = db.execute(
        select(ServiceRequest, DemoSession, Customer.profile, Customer.label)
        .join(DemoSession, DemoSession.id == ServiceRequest.session_id)
        .join(Customer, Customer.id == DemoSession.customer_id)
        .where(is_waiting)
    ).all()
    # A request can come to a person later, for example after an automatic decline.
    since = dict(
        db.execute(
            select(AuditLog.request_id, func.max(AuditLog.created_at))
            .join(ServiceRequest, ServiceRequest.id == AuditLog.request_id)
            .where(is_waiting, AuditLog.next_step == "human")
            .group_by(AuditLog.request_id)
        ).all()
    )
    return [
        QueueItem(
            id=request.id,
            title=title(request),
            why=why(request),
            customer=custom.label_of(profile, label),
            band=risk["band"] if (risk := _risk(request)) else None,
            created_at=request.created_at,
            waiting_since=since.get(request.id, request.created_at),
            person_here=service.person_is_here(session),
        )
        for request, session, profile, label in sorted(waiting, key=lambda row: _priority(row[0]))
    ]


def stats(db: Session) -> Stats:
    """Four counters. The first two describe the queue, the others the last 24 hours."""
    waiting = [item.waiting_since for item in queue(db)]
    since = service.now() - timedelta(days=1)
    # Every reviewer has to write a note, also to close a request. So a note means a person.
    by_person = ServiceRequest.review_note.is_not(None)
    # Handled: finished, or waiting for a person. Left out are requests that the customer has
    # stopped (cancelled) and those where the customer still has to answer.
    finished = ServiceRequest.waiting_for.is_(None) & ServiceRequest.outcome.in_(
        ("approved", "declined", "closed")
    )
    handled = finished | (ServiceRequest.waiting_for == "human")
    alone = finished & ServiceRequest.outcome.in_(("approved", "declined")) & ~by_person
    recent = ServiceRequest.created_at > since

    def count(*conditions) -> int:
        return db.scalar(select(func.count()).select_from(ServiceRequest).where(*conditions))

    return Stats(
        waiting=len(waiting),
        oldest_waiting_since=min(waiting, default=None),
        decided_by_person=count(by_person, ServiceRequest.finished_at > since),
        without_person=count(recent, alone),
        handled=count(recent, handled),
    )


def _risk(request: ServiceRequest) -> dict | None:
    """What the page shows. Two requests can only be closed, so nobody needs the risk there."""
    if request.risk is None or not _is_limit(request):
        return None
    sentences = {name: [rewrite(s) for s in request.risk[name]] for name in ("raises", "lowers")}
    return {**request.risk, **sentences}


def _is_limit(request: ServiceRequest) -> bool:
    """Income, debts and the risk are only shown for these."""
    if request.reason == "two_requests":
        return False
    known = "intent" in request.fields.get("by_person", {})
    return request.intent == "limit_increase" or (
        not known and "limit_increase" in request.fields["found"]
    )


def why(request: ServiceRequest) -> str:
    text = WHY.get(request.reason, request.reason)
    if request.trust_tier >= 2:
        text += f" Warning: {facts.TRUST.get(request.trust_reason, request.trust_reason)}."
    return text


def _action(request: ServiceRequest, account: Account) -> str | None:
    """What "approve" would do, in words. None if it is not clear what to do."""
    fields = request.fields
    if request.reason == "two_requests":
        return None  # one button can't do two things, and must not hide that one is left
    if progress.missing(request, account):
        return None  # above all, no action for a guess that the customer has not confirmed
    if request.intent == "fee_refund":
        fee = next((f for f in account.fees if f.id == fields.get("fee_id")), None)
        return f"Refund: {service.fee_label(fee)}" if fee else None
    if request.intent == "card_replacement" and fields.get("card_reason"):
        return f"Send a new card (reason: {fields['card_reason']})"
    if request.intent == "limit_increase" and fields.get("requested_limit"):
        return f"Set the credit limit to {indian(fields['requested_limit'])} rupees"
    return None


def _obstacle(db: Session, request: ServiceRequest, account: Account) -> str | None:
    """Why the action can't be done any more, or None."""
    if request.intent == "fee_refund":
        fee = next(f for f in account.fees if f.id == request.fields["fee_id"])
        return "This fee has already been refunded" if fee.refunded_on else None
    if request.intent == "card_replacement":
        newer = db.scalar(
            select(ServiceRequest.id).where(
                ServiceRequest.session_id == request.session_id,
                ServiceRequest.intent == "card_replacement",
                ServiceRequest.outcome == "approved",
                ServiceRequest.finished_at > request.created_at,
            )
        )
        return "A new card was already sent after this request" if newer else None
    if request.fields["requested_limit"] <= account.credit_limit:
        return "The credit limit is already that high"
    return None


MISSING = {
    "intent": "What does the customer want?",
    "fee": "Which fee is meant?",
    "card_reason": "Why is a new card needed?",
    "limit": "Which credit limit is wanted, in total?",
}


def _missing(request: ServiceRequest, account: Account) -> MissingView | None:
    name = progress.missing(request, account)
    if name is None:
        return None
    choices = {
        "intent": service.INTENT_LABELS,
        "fee": {str(fee.id): service.fee_label(fee) for fee in account.fees},
        "card_reason": service.REASON_LABELS,
        "limit": {},
    }[name]
    is_number = name == "limit"
    return MissingView(
        name=name,
        question=MISSING[name],
        options=[OptionView(value=value, label=label) for value, label in choices.items()],
        above=account.credit_limit if is_number else None,
        at_most=extract.MAX_LIMIT if is_number else None,
    )


def detail(db: Session, request_id: int) -> ReviewDetail:
    request = db.get(ServiceRequest, request_id)
    if request is None:
        raise service.NotFound
    session = db.get(DemoSession, request.session_id)
    service.give_back_if_late(db, session)
    card = db.scalar(select(Card).where(Card.session_id == session.id))
    account = service.read_account(db, card)
    messages = db.scalars(
        select(Message)
        .where(Message.conversation_id == session.conversation_id)
        .order_by(Message.id)
    )
    audit = db.scalars(
        select(AuditLog).where(AuditLog.request_id == request.id).order_by(AuditLog.id)
    ).all()
    action = _action(request, account)
    is_open = request.waiting_for == "human"
    today = service.now().date()
    if is_open:
        shown = (
            facts.summary(request, account, service.profile_of(db, session), today),
            facts.checks(request, account, today),
        )
    else:
        shown = facts.saved(audit)  # as they were, or nothing for an old request
    summary, checks = shown or ([], [])
    risk = _risk(request)
    is_limit = _is_limit(request)
    buttons = [] if not is_open else ["approve", "decline"] if action else ["close"]
    return ReviewDetail(
        id=request.id,
        title=title(request),
        why=why(request),
        customer=service.customer_label(db, session),
        card=CardView(
            status=account.status.replace("_", " "),
            credit_limit=account.credit_limit,
            fees=[
                FeeView(label=service.fee_label(fee), refunded=fee.refunded_on is not None)
                for fee in account.fees
            ],
        ),
        address_changed_on=account.address_changed_on,
        replaced_on=list(account.replaced_on),
        messages=[MessageView(id=m.id, role=m.role, text=m.text) for m in messages],
        person_here=service.person_is_here(session),
        action=action,
        obstacle=_obstacle(db, request, account) if action and is_open else None,
        buttons=buttons,
        missing=_missing(request, account),
        limit_change=facts.limit_change(summary) if is_limit else None,
        summary=summary,
        checks=checks,
        to_check=facts.to_check(request, account, today, bool(action)) if is_open else [],
        says=facts.says(request),
        history=facts.history(db, request) if shown else [],
        decline_reasons=[
            DeclineView(key=key, message=message)
            for key, message in facts.decline_messages(request, account, today).items()
            if "decline" in buttons
        ],
        is_limit_increase=is_limit,
        risk=risk,
        support_line=SUPPORT_LINE if risk else None,
        outcome=request.outcome,
        audit=[
            AuditView(
                created_at=row.created_at,
                actor=row.actor,
                reason=row.reason,
                next_step=row.next_step,
                outcome=row.outcome,
                tier=row.tier,
                trust_reason=row.trust_reason,
                note=row.input.get("note"),
            )
            for row in audit
        ],
    )


# ---------- deciding ----------

DONE = {
    "fee_refund": "Your fee has been refunded.",
    "card_replacement": "A new card is on its way.",
    "limit_increase": "Your new credit limit is active.",
}


class WrongReason(Exception):
    """This reason to decline does not fit this request, or is not true."""


def _lock_waiting(db: Session, request_id: int) -> tuple[DemoSession, Card, ServiceRequest]:
    """The same lock as the chat. The request must still wait for a person."""
    request = db.get(ServiceRequest, request_id)
    if request is None:
        raise service.NotFound
    session, card = service.lock(db, request.session_id)
    db.refresh(request)  # it may have changed while we waited for the lock
    if request.waiting_for != "human":
        raise service.NotPossible("Someone has already handled this request")
    return session, card, request


def fill_in(db: Session, request_id: int, name: str, value: str) -> None:
    session, card, request = _lock_waiting(db, request_id)
    service.fill_in(db, session, card, request, name, value)


def change_chat(db: Session, request_id: int, action: str) -> None:
    session, _, _ = _lock_waiting(db, request_id)
    if action == "take_over":
        service.take_over(db, session)
    else:
        service.give_back(db, session, "reviewer", "button")


def write(db: Session, request_id: int, text: str, client_id: uuid.UUID) -> None:
    session, _, _ = _lock_waiting(db, request_id)
    service.write_as_person(db, session, text, client_id)


def act(
    db: Session, request_id: int, action: str, note: str, decline_reason: str | None = None
) -> None:
    """Approve, decline or close, under the same lock as the chat."""
    session, card, request = _lock_waiting(db, request_id)
    account = service.read_account(db, card)
    clear = _action(request, account)
    if (action == "close") != (clear is None):
        raise service.NotPossible("This action does not fit the request")
    # Saved with the decision: what the reviewer knew, before anything changes.
    today = service.now().date()
    profile = service.profile_of(db, session)
    seen = {
        "summary": [line.model_dump() for line in facts.summary(request, account, profile, today)],
        "checks": [line.model_dump() for line in facts.checks(request, account, today)],
    }
    if action == "approve":
        if obstacle := _obstacle(db, request, account):
            raise service.NotPossible(obstacle)
        service.perform(db, card, request)
        message = f"A person approved your request. {DONE[request.intent]} {service.DEMO_NOTE}"
        outcome = "approved"
    elif action == "decline":
        reasons = facts.decline_messages(request, account, today)
        if decline_reason not in reasons:
            raise WrongReason
        message, outcome = reasons[decline_reason], "declined"
        seen["decline_reason"] = decline_reason
    else:
        message, outcome = "A person looked at your request and closed it.", "closed"
        if request.reason == "two_requests":
            message += " If you still need something, please send one request at a time."

    request.outcome, request.review_note = outcome, note
    request.waiting_for, request.finished_at = None, service.now()
    extra.end(request)
    service.say(db, session, "assistant", message)
    next_step = "act" if outcome == "approved" else "none"
    service.audit(
        db, request, "reviewer", next_step, f"reviewer_{outcome}", {"note": note, **seen}, outcome
    )
    if not service.with_a_person(db, session.id):  # it was the last one of this chat
        service.give_back(db, session, "reviewer", "decision", last=request)
