"""The human side: sign in, the queue, and what a reviewer can do with a request."""

import hashlib
import hmac
import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import facts, service
from app.config import get_settings
from app.engine import Account
from app.models import AuditLog, Card, Customer, DemoSession, Message, ServiceRequest
from app.money import indian, rewrite
from app.profiles import PROFILES, full_label
from app.schemas import (
    AuditView,
    CardView,
    DeclineView,
    FeeView,
    MessageView,
    QueueItem,
    ReviewDetail,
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
    waiting = db.scalars(select(ServiceRequest).where(is_waiting))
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
            band=risk["band"] if (risk := _risk(request)) else None,
            created_at=request.created_at,
            waiting_since=since.get(request.id, request.created_at),
        )
        for request in sorted(waiting, key=_priority)
    ]


def _risk(request: ServiceRequest) -> dict | None:
    """What the page shows. Two requests can only be closed, so nobody needs the risk there."""
    if request.risk is None or request.reason == "two_requests":
        return None
    sentences = {name: [rewrite(s) for s in request.risk[name]] for name in ("raises", "lowers")}
    return {**request.risk, **sentences}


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


def detail(db: Session, request_id: int) -> ReviewDetail:
    request = db.get(ServiceRequest, request_id)
    if request is None:
        raise service.NotFound
    session = db.get(DemoSession, request.session_id)
    card = db.scalar(select(Card).where(Card.session_id == session.id))
    account = service.read_account(db, card)
    customer = db.get(Customer, session.customer_id)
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
            facts.summary(request, account, PROFILES.get(customer.profile), today),
            facts.checks(request, account, today),
        )
    else:
        shown = facts.saved(audit)  # as they were, or nothing for an old request
    summary, checks = shown or ([], [])
    risk = _risk(request)
    buttons = [] if not is_open else ["approve", "decline"] if action else ["close"]
    return ReviewDetail(
        id=request.id,
        title=title(request),
        why=why(request),
        customer=full_label(customer.profile) if customer.profile in PROFILES else customer.label,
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
        action=action,
        obstacle=_obstacle(db, request, account) if action and is_open else None,
        buttons=buttons,
        summary=summary,
        checks=checks,
        to_check=facts.to_check(request, account, today, bool(action)) if is_open else [],
        history=facts.history(db, request) if shown else [],
        decline_reasons=[
            DeclineView(key=key, message=message)
            for key, message in facts.decline_messages(request, account, today).items()
            if "decline" in buttons
        ],
        is_limit_increase=request.reason != "two_requests"
        and "limit_increase" in (request.intent, *request.fields["found"]),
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


def act(
    db: Session, request_id: int, action: str, note: str, decline_reason: str | None = None
) -> None:
    """Approve, decline or close, under the same lock as the chat."""
    request = db.get(ServiceRequest, request_id)
    if request is None:
        raise service.NotFound
    session, card = service.lock(db, request.session_id)
    db.refresh(request)  # it may have changed while we waited for the lock
    if request.waiting_for != "human":
        raise service.NotPossible("Someone has already handled this request")

    account = service.read_account(db, card)
    clear = _action(request, account)
    if (action == "close") != (clear is None):
        raise service.NotPossible("This action does not fit the request")
    # Saved with the decision: what the reviewer knew, before anything changes.
    today = service.now().date()
    profile = PROFILES.get(db.get(Customer, session.customer_id).profile)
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
    service.say(db, session, "assistant", message)
    next_step = "act" if outcome == "approved" else "none"
    service.audit(
        db, request, "reviewer", next_step, f"reviewer_{outcome}", {"note": note, **seen}, outcome
    )
