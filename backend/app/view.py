"""What the chat page shows for one session. The page draws exactly this and knows no rules."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import extra, otp, progress, reader, service
from app.models import Card, DemoSession, Message, ServiceRequest
from app.schemas import (
    ButtonView,
    CardView,
    EndingView,
    ExtraView,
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
    if request.intent != "other" and not progress.understood(request):
        return f"{TITLES[request.intent]} (not confirmed)"  # only a guess of the intent model
    return TITLES[request.intent]


def session_view(db: Session, session_id: uuid.UUID) -> SessionResponse:
    session = db.get(DemoSession, session_id)
    if session is None:
        raise service.NotFound
    service.give_back_if_late(db, session)
    here = service.person_is_here(session)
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
    newest = requests[-1] if requests else None
    end = progress.ending(newest)
    return SessionResponse(
        session_id=session_id,
        customer=service.customer_label(db, session),
        card=CardView(
            status=account.status.replace("_", " "),
            credit_limit=account.credit_limit,
            fees=[
                FeeView(label=service.fee_label(fee), refunded=fee.refunded_on is not None)
                for fee in account.fees
            ],
        ),
        messages=[message_view(m) for m in messages],
        prompt=None if here else _prompt(requests, account, messages[-1] if messages else None),
        waiting_for_person=[title(r) for r in requests if r.waiting_for == "human"],
        progress=progress.steps(newest),
        ending=EndingView(title=title(newest), text=end) if end else None,
        person_here=here,
        extra=_extra(requests),
        reader_on=reader.is_on(),
    )


def _extra(requests: list[ServiceRequest]) -> ExtraView | None:
    request = next((r for r in requests if r.waiting_for == "human" and extra.current(r)), None)
    if request is None:
        return None
    question, choices = extra.QUESTIONS[extra.current(request)]
    labels = [*enumerate(choices), ("skip", extra.SKIP)]
    return ExtraView(
        question=question,
        number=len(request.extra["answers"]) + 1,
        of=len(request.extra["questions"]),
        buttons=[_button("extra", extra.value(request, key), label) for key, label in labels],
    )


def message_view(message: Message) -> MessageView:
    return MessageView(id=message.id, role=message.role, text=message.text, info=message.info)


def _prompt(
    requests: list[ServiceRequest], account, last_message: Message | None
) -> PromptView | None:
    """The buttons under the chat: for the open question, or after a decline."""
    request = next((r for r in requests if r.waiting_for not in (None, "human")), None)
    if request is None and last_message is not None and last_message.info:
        value = f"{service.ANSWERED}{last_message.id}"
        return PromptView(kind="answered", buttons=[_button("person", value, "Talk to a person")])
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
