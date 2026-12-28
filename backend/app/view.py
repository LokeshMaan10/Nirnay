"""What the chat page shows for one session. The page draws exactly this and knows no rules."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import otp, service
from app.models import Card, Customer, DemoSession, Message, ServiceRequest
from app.profiles import PROFILES, full_label
from app.schemas import (
    ButtonView,
    CardView,
    FeeView,
    MessageView,
    PromptView,
    SessionResponse,
)

TITLES = {
    "fee_refund": "Fee refund",
    "card_replacement": "New card",
    "limit_increase": "Higher credit limit",
    "other": "Other request",
}


def title(request: ServiceRequest) -> str:
    """What the request is about. With two requests in one, both."""
    if request.reason == "two_requests":
        return " and ".join(TITLES[name] for name in request.fields["found"])
    return TITLES[request.intent]


def session_view(db: Session, session_id: uuid.UUID) -> SessionResponse:
    session = db.get(DemoSession, session_id)
    if session is None:
        raise service.NotFound
    customer = db.get(Customer, session.customer_id)
    card = db.scalar(select(Card).where(Card.session_id == session_id))
    account = service.read_account(db, card)
    messages = db.scalars(
        select(Message)
        .where(Message.conversation_id == session.conversation_id)
        .order_by(Message.id)
    ).all()
    requests = db.scalars(
        select(ServiceRequest)
        .where(ServiceRequest.session_id == session_id)
        .order_by(ServiceRequest.id)
    ).all()
    label = full_label(customer.profile) if customer.profile in PROFILES else customer.label
    return SessionResponse(
        session_id=session_id,
        customer=label,
        card=CardView(
            status=account.status.replace("_", " "),
            credit_limit=account.credit_limit,
            fees=[
                FeeView(label=service.fee_label(fee), refunded=fee.refunded_on is not None)
                for fee in account.fees
            ],
        ),
        messages=[MessageView(id=m.id, role=m.role, text=m.text) for m in messages],
        prompt=_prompt(requests, account),
        waiting_for_person=[title(r) for r in requests if r.waiting_for == "human"],
    )


def _prompt(requests: list[ServiceRequest], account) -> PromptView | None:
    """The buttons under the chat: for the open question, or after a decline."""
    request = next((r for r in requests if r.waiting_for not in (None, "human")), None)
    if request is None:
        newest = requests[-1] if requests else None
        if newest is None or not service.can_ask_person(newest):
            return None
        return PromptView(kind="declined", buttons=[_person(newest)])

    kind = request.waiting_for
    if kind == "confirm":
        return PromptView(kind=kind, buttons=[_button("yes", "", "Yes"), _button("no", "", "No")])
    if kind == "otp":
        code = otp.demo_sms(request.id, service.now())
        return PromptView(kind=kind, buttons=[_button("no", "", "Cancel")], demo_sms=code)
    if kind == "guess":
        buttons = [_button(kind, "yes", "Yes"), _button(kind, "no", "No")]
    elif kind == "intent":
        buttons = [_button(kind, v, label) for v, label in service.INTENT_LABELS.items()]
    elif kind == "card_reason":
        buttons = [_button(kind, v, label) for v, label in service.REASON_LABELS.items()]
    elif kind == "fee":
        buttons = [_button(kind, str(f.id), service.fee_label(f)) for f in account.fees]
    else:
        buttons = []  # a limit has to be typed
    return PromptView(kind=kind, buttons=[*buttons, _person(request)])


def _person(request: ServiceRequest) -> ButtonView:
    text = "Ask a person" if request.outcome == "declined" else "Talk to a person"
    return _button("person", str(request.id), text)


def _button(action: str, value: str, label: str) -> ButtonView:
    return ButtonView(action=action, value=value, label=label)
