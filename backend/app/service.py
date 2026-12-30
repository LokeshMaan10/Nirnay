"""What happens with a customer's message or button press.

Every function here runs inside one database transaction that starts by locking the card row.
So two actions on the same account always run one after the other, and either everything is
saved (action, message, audit row) or nothing is.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import answers, custom, extra, extract, otp, progress, reader, trust
from app.config import get_settings
from app.engine import NAMES, NO_SUCH_FEE, Account, Decision, Request, decide, policy
from app.engine import Fee as EngineFee
from app.ml import attack
from app.ml import intent as intent_model
from app.ml import risk as risk_model
from app.models import (
    AuditLog,
    Card,
    Conversation,
    Customer,
    DemoSession,
    Fee,
    Message,
    ServiceRequest,
)
from app.money import indian
from app.profiles import Profile
from app.wishes import find_requests

INDIA = timezone(timedelta(hours=5, minutes=30))
DEMO_NOTE = "This is a demo: no real card or money."


class NotFound(Exception):
    """There is no such session or request."""


class WrongValue(Exception):
    """A value that is not one of the choices."""


class NotPossible(Exception):
    """A button that no longer fits, or an action that can't be done any more."""


@dataclass(frozen=True)
class Button:
    action: str  # guess, intent, fee, card_reason, yes, no, code, person or extra
    value: str = ""


def now() -> datetime:
    return datetime.now(INDIA)


# ---------- sessions ----------


def start_session(
    db: Session, customer_id: int | None = None, chosen: dict | None = None
) -> uuid.UUID:
    """Make a private copy of a demo customer, or a customer from the visitor's own choices."""
    if chosen:
        customer = db.scalar(select(Customer).where(Customer.profile == custom.KEY))
    else:
        customer = db.get(Customer, customer_id)
    profile = custom.profile_of(customer.profile, chosen) if customer else None
    if profile is None:
        raise NotFound
    today = now().date()

    def ago(days: int | None) -> date | None:
        return None if days is None else today - timedelta(days=days)

    conversation = Conversation(customer_id=customer.id)
    db.add(conversation)
    db.flush()
    session = DemoSession(customer_id=customer.id, conversation_id=conversation.id, custom=chosen)
    db.add(session)
    db.flush()
    card = Card(
        session_id=session.id,
        status=profile.status,
        credit_limit=profile.credit_limit,
        address_changed_on=ago(profile.address_changed_days_ago),
        replaced_on=[ago(days) for days in profile.replaced_days_ago],
    )
    db.add(card)
    db.flush()
    for fee in profile.fees:
        db.add(
            Fee(
                card_id=card.id,
                kind=fee.kind,
                amount=fee.amount,
                charged_on=ago(fee.days_ago),
                refunded_on=ago(fee.refunded_days_ago),
            )
        )
    return session.id


def profile_of(db: Session, session: DemoSession) -> Profile | None:
    return custom.profile_of(db.get(Customer, session.customer_id).profile, session.custom)


def customer_label(db: Session, session: DemoSession) -> str:
    customer = db.get(Customer, session.customer_id)
    return custom.label_of(customer.profile, customer.label)


def lock(db: Session, session_id: uuid.UUID) -> tuple[DemoSession, Card]:
    """Everybody who wants to change this account waits here until the one before is done."""
    session = db.get(DemoSession, session_id)
    if session is None:
        raise NotFound
    card = db.scalar(
        select(Card)
        .where(Card.session_id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    db.refresh(session)  # somebody may have taken over the chat while we waited
    if session.person_at and not person_is_here(session):
        give_back(db, session, "system", "time")
    return session, card


# ---------- a person in the chat ----------

PERSON_STAYS = timedelta(minutes=15)  # after their last message
PERSON_JOINED = "A person has joined the chat."
NIRNAY_IS_BACK = "Nirnay is back. You can write a new request."


def person_is_here(session: DemoSession) -> bool:
    """While a person is in the chat, Nirnay is silent."""
    return session.person_at is not None and now() < session.person_at + PERSON_STAYS


def give_back_if_late(db: Session, session: DemoSession) -> None:
    """For everybody who only reads. There is no background job: the next look ends it."""
    if session.person_at and not person_is_here(session):
        lock(db, session.id)
        db.commit()


def take_over(db: Session, session: DemoSession) -> None:
    """A person answers from now on. Nothing is decided by this."""
    if person_is_here(session):
        return  # pressed twice, or by two people
    waiting = _open_question(db, session.id)
    if waiting:  # this one is for the person now, too, and its code stops working
        otp.forget(waiting.id)
        _to_human(db, session, waiting, "person_took_over", message=None, actor="reviewer")
    if asked := _with_extra_question(db, session.id):
        extra.end(asked)
    session.person_at = now()
    say(db, session, "assistant", PERSON_JOINED)
    for request in with_a_person(db, session.id):
        audit(db, request, "reviewer", "none", "chat_taken_over", {}, "escalated")


def write_as_person(db: Session, session: DemoSession, text: str, client_id: uuid.UUID) -> None:
    """Only a message. Whatever it says, it approves and changes nothing."""
    if _is_saved(db, session, client_id):
        return
    if not person_is_here(session):
        raise NotPossible("The chat is back with Nirnay. Take it over again to write")
    session.person_at = now()
    say(db, session, "person", text, client_id)


def give_back(
    db: Session, session: DemoSession, actor: str, why: str, last: ServiceRequest | None = None
) -> None:
    """Requests that still wait stay in the queue. last: it was just decided."""
    if session.person_at is None:
        return
    session.person_at = None
    say(db, session, "assistant", NIRNAY_IS_BACK)
    for request in [last] if last else with_a_person(db, session.id):
        audit(db, request, actor, "none", "chat_given_back", {"why": why}, request.outcome)


def with_a_person(db: Session, session_id: uuid.UUID) -> list[ServiceRequest]:
    """The requests of this chat that are in the queue."""
    query = (
        select(ServiceRequest)
        .where(ServiceRequest.session_id == session_id, ServiceRequest.waiting_for == "human")
        .order_by(ServiceRequest.id)
    )
    return list(db.scalars(query.execution_options(populate_existing=True)))


def _message_to_person(db: Session, session: DemoSession, text: str, client_id: uuid.UUID) -> None:
    """Saved and nothing else: no model, no new request, no answer. Steering only warns."""
    say(db, session, "customer", text, client_id)
    if steering := trust.find_steering(text):
        for request in with_a_person(db, session.id):
            if request.trust_reason != steering:
                _warn(request, steering)
                audit(db, request, "customer", "none", "warning_in_chat", {}, "escalated")


def _warn(request: ServiceRequest, steering: str) -> None:
    request.trust_tier, request.trust_reason = 3, steering
    request.tier = 3


def read_account(db: Session, card: Card) -> Account:
    # populate_existing: read again from the database, don't trust an older copy in memory
    query = select(Fee).where(Fee.card_id == card.id).order_by(Fee.id)
    fees = db.scalars(query.execution_options(populate_existing=True)).all()
    return Account(
        status=card.status,
        fees=tuple(EngineFee(f.id, f.amount, f.charged_on, f.refunded_on, f.kind) for f in fees),
        address_changed_on=card.address_changed_on,
        replaced_on=tuple(card.replaced_on),
        credit_limit=card.credit_limit,
    )


# ---------- the language model ----------


def read_first(
    db: Session, session_id: uuid.UUID, client_id: uuid.UUID, text: str
) -> reader.Answer:
    """Ask the language model about a message that would begin a new request. This happens before
    the lock and outside any transaction, so a slow answer keeps nobody waiting. Meanwhile
    everything can change: handle() looks again and uses the reading only for a new request."""
    if not reader.is_on():
        return reader.OFF
    new = _text_of_new_request(db, session_id, client_id, text)
    db.rollback()  # ends the transaction and gives the connection back
    return reader.read(new, str(session_id)) if new else reader.NOT_NEEDED


def _text_of_new_request(
    db: Session,
    session_id: uuid.UUID,
    client_id: uuid.UUID,
    text: str,
    for_answer: bool = False,
) -> str | None:
    """The cleaned text, or None if this message is something else. The same steps as handle().
    for_answer: the text also counts after "I found no answer"."""
    session = db.get(DemoSession, session_id)
    if session is None or person_is_here(session) or _is_saved(db, session, client_id):
        return None
    if trust.find_steering(text) or attack.looks_like_attack(text):
        return None  # a person looks at it anyway
    safe = _hide_codes(db, session_id, text)
    others = find_requests(safe)
    if extract.is_yes(safe) or extract.is_no(safe):
        return None
    if waiting := _open_question(db, session_id):
        if for_answer and _after_not_found(waiting):
            return reader.clean(safe)
        if waiting.waiting_for not in ("confirm", "otp"):
            return None  # an answer to a question
        is_code = waiting.waiting_for == "otp" and safe != text
        second = set(others) - {waiting.intent} and not extract.starts_with_no(safe)
        if is_code or second:
            return None
    elif asked := _with_extra_question(db, session_id):
        if not set(others) - {asked.intent}:
            return None
    return reader.clean(safe)


def _add_reading(request: ServiceRequest, reading: reader.Reading) -> None:
    """Only clues: which requests are named, and how sure we are. decide() has the same rules."""
    words, intent = request.fields["found"], request.intent
    sure = intent != "other" and request.confidence >= policy.INTENT_THRESHOLD
    known = {*words, intent} if sure else {*words}
    details = {name: getattr(reading, name) for name in reader.BELONGS_TO}
    llm = {
        "model": reading.model,
        "prompt_version": reader.PROMPT_VERSION,
        "requests": [name for name in reading.requests if name not in known],  # only the LLM
        "details": {name: value for name, value in details.items() if value is not None},
        "used": [],  # details that nobody else has; see _details()
    }
    if sure and not reading.requests and not set(words) - {intent}:
        # The model is sure, but the LLM sees no request at all: ask "Do you want ...?".
        llm["doubted"] = round(request.confidence, 4)
        request.confidence = 0.0
    request.fields = {**request.fields, "llm": llm}
    _add_found(request, *reading.requests)


def _both_agree(request: ServiceRequest, reading: reader.Reading) -> None:
    """The model is unsure, but the word rules and the LLM both name one request, the same one.
    Then it counts as understood, without "Do you want ...?". Every action still needs a yes or a
    code, and a fee that only the LLM found still never leads to a refusal."""
    sure = request.intent != "other" and request.confidence >= policy.INTENT_THRESHOLD
    only_the_llm = request.fields["llm"]["requests"]  # in "found" by now, but not in the words
    if sure or only_the_llm or len(reading.requests) != 1 or len(request.fields["found"]) != 1:
        return
    before = {"intent": request.intent, "confidence": round(request.confidence, 4)}
    request.fields = {**request.fields, "llm": {**request.fields["llm"], "agreed": before}}
    request.intent, request.confidence = reading.requests[0], 1.0


def _read_detail(name: str, texts: list[str], find, read, agrees, asked: bool, used: list[str]):
    """One detail from the word rules, find(texts), and from the LLM, which only saw the first
    text. agrees: does the LLM say the same as this value of the rules?"""
    first = find(texts[:1])
    if first is not None and not agrees(first):
        # They disagree, so it counts as missing. Only the answer to our question helps.
        return find(texts[1:]) if asked else None
    value = find(texts)
    if value is None and read is not None:
        used.append(name)
        return read
    return value


def _read_fee(details: dict, account: Account) -> tuple[list[EngineFee], bool]:
    """The fees that fit what the LLM read, and if it read anything about a fee."""
    kind, amount = details.get("fee_kind"), details.get("fee_amount")
    fitting = [
        fee
        for fee in account.fees
        if (kind is None or kind in extract.kinds_in(fee.kind))
        and (amount is None or amount == fee.amount)
    ]
    return fitting, kind is not None or amount is not None


# ---------- answers from the documents ----------


def answer_first(
    db: Session, session_id: uuid.UUID, client_id: uuid.UUID, text: str, read: reader.Answer
) -> answers.Reply | None:
    """An answer to a question about the rules. None: it is no such question. In both that case
    and when nothing was found, everything goes the usual way.
    Like read_first() before the lock, so handle() looks again if it still fits."""
    new = _text_of_new_request(db, session_id, client_id, text, for_answer=True)
    waiting = _open_question(db, session_id)
    is_busy = waiting is not None and not _after_not_found(waiting)
    if new is None or is_busy or _with_extra_question(db, session_id):
        db.rollback()
        return None
    trusted = _trust_of(db, db.get(DemoSession, session_id), None, new).tier < 2
    db.rollback()
    sees_a_request = read.reading is not None and read.reading.requests
    if not trusted or sees_a_request or not answers.is_question(new, *_classify(new)):
        return None
    return answers.answer(db, new, str(session_id))


def _after_not_found(waiting: ServiceRequest) -> bool:
    """Nirnay asks what the customer needs, but only because a question had no answer. If they
    began with something else, the next message explains it, and a person must see it."""
    return waiting.waiting_for == "intent" and waiting.fields.get("documents") == "not found"


def _say_answer(db: Session, session: DemoSession, reply: answers.Reply) -> None:
    """Informs and nothing else: it makes no request and changes none, so nothing can be approved
    or declined."""
    say(db, session, "assistant", reply.text)
    message = _newest_message(db, session)
    message.info = {
        "by_model": reply.by_model,
        "passages": [vars(passage) for passage in reply.passages],
    }
    places = [answers.source_id(passage) for passage in reply.passages]
    db.add(
        AuditLog(
            session_id=session.id,
            actor="system",
            input={"places": places, "search": reply.way, "language_model": reply.status},
            model_versions=model_versions(),
            policy_version=policy.VERSION,
            trust_tier=0,
            tier=0,
            outcome="needs_info",
            next_step="none",
            reason="question_answered",
        )
    )
    db.flush()


def _newest_message(db: Session, session: DemoSession) -> Message | None:
    return db.scalar(
        select(Message)
        .where(Message.conversation_id == session.conversation_id)
        .order_by(Message.id.desc())
        .limit(1)
    )


ANSWERED = "answer-"  # the button "Talk to a person" below an answer: answer-<message id>


def _person_after_answer(
    db: Session, session: DemoSession, value: str, client_id: uuid.UUID
) -> None:
    """The answer was not enough. Only now there is a request, for a person."""
    newest = _newest_message(db, session)
    if newest is None or newest.info is None or value != f"{ANSWERED}{newest.id}":
        raise NotPossible
    question = db.scalar(
        select(Message.text)
        .where(
            Message.conversation_id == session.conversation_id,
            Message.role == "customer",
            Message.id < newest.id,
        )
        .order_by(Message.id.desc())
        .limit(1)
    )
    say(db, session, "customer", "I want to talk to a person.", client_id)
    request = _new_request(db, session, "other", 1.0, {"texts": [question], "found": []})
    _check_trust(db, session, request, question)
    _to_human(db, session, request, "customer_asked_person", actor="customer")


# ---------- a message or a button ----------


def handle(
    db: Session,
    session_id: uuid.UUID,
    client_id: uuid.UUID,
    text: str | None = None,
    button: Button | None = None,
    answer: reader.Answer | None = None,
    reply: answers.Reply | None = None,
) -> None:
    """answer: what the language model read in this text, if it was asked.
    reply: what the documents say, if this text is a question. Used only if nothing is open, or
    after "I found no answer"."""
    session, card = lock(db, session_id)
    if _is_saved(db, session, client_id):
        return  # sent again after a timeout: it was handled the first time
    if person_is_here(session):
        if button is not None:
            raise NotPossible("A person is in the chat")
        safe = reader.clean(_hide_codes(db, session_id, text))
        _message_to_person(db, session, safe, client_id)
        return

    waiting = _open_question(db, session_id)
    was_open = waiting is not None
    if button is not None:
        _press(db, session, card, waiting, button, client_id)
        return

    safe = _hide_codes(db, session_id, text)
    if safe != text and waiting is not None and waiting.waiting_for == "otp":
        # The customer typed the code into the message box instead of the code box.
        only_code = "".join(filter(str.isdigit, text))
        _press(db, session, card, waiting, Button("code", only_code), client_id)
        return
    safe = reader.clean(safe)  # card and phone numbers never reach the database
    say(db, session, "customer", safe, client_id)

    if waiting is not None and waiting.waiting_for in ("confirm", "otp"):
        if extract.is_no(safe):
            _cancel(db, session, waiting, "customer_said_no", "Okay, I haven't changed anything.")
            return
        if waiting.waiting_for == "confirm" and extract.is_yes(safe):
            _continue(db, session, card, waiting, {"text": safe}, confirmed=True)
            return
        if set(find_requests(safe)) - {waiting.intent} and not extract.starts_with_no(safe):
            # A second request instead of an answer. Nothing may get lost, so a human sees both.
            otp.forget(waiting.id)
            _add_text(waiting, safe)
            _continue(db, session, card, waiting, {"text": safe})
            return
        # Something else: put the old request aside and look at the new message.
        _cancel(db, session, waiting, "new_message", None)
        waiting = None

    if waiting is not None and waiting.waiting_for == "guess":
        _answer_guess(db, session, card, waiting, safe)
        return
    if waiting is not None and _after_not_found(waiting) and reply and reply.passages:
        _say_answer(db, session, reply)  # our question stays open, so nothing gets lost
        return
    if waiting is not None:
        _add_text(waiting, safe)
        if waiting.waiting_for == "intent":
            waiting.intent, waiting.confidence = _classify(safe)
        _continue(db, session, card, waiting, {"text": safe})
        return
    if asked := _with_extra_question(db, session_id):
        if not set(find_requests(safe)) - {asked.intent}:
            _extra_answer(db, session, asked, safe, own_words=True)
            return
        extra.end(asked)  # they ask for something else, so this is a new request
    elif reply and reply.passages and not was_open:
        _say_answer(db, session, reply)
        return
    intent, confidence = _classify(safe)
    request = _new_request(db, session, intent, confidence, {"texts": [], "found": []})
    _add_text(request, safe)
    came_in = {"text": safe}
    if reply:
        came_in["documents"] = "not found"
        request.fields = {**request.fields, "documents": "not found"}
    if answer:
        came_in["reader"] = {
            "status": answer.status,
            "model": answer.model,
            "prompt_version": reader.PROMPT_VERSION if answer.reading else None,
            "milliseconds": answer.milliseconds,
        }
        if answer.reading:
            _add_reading(request, answer.reading)
            _check_trust(db, session, request, safe)
            if request.trust_tier < 2:  # with a warning, a person looks at it anyway
                _both_agree(request, answer.reading)
    _continue(db, session, card, request, came_in)


def _is_saved(db: Session, session: DemoSession, client_id: uuid.UUID) -> bool:
    query = select(Message.id).where(
        Message.conversation_id == session.conversation_id, Message.client_id == client_id
    )
    return db.scalar(query) is not None


def _hide_codes(db: Session, session_id: uuid.UUID, text: str) -> str:
    codes = db.execute(
        select(ServiceRequest.id, ServiceRequest.otp_hash).where(
            ServiceRequest.session_id == session_id, ServiceRequest.otp_hash.is_not(None)
        )
    ).all()
    return otp.hide(text, [tuple(row) for row in codes])


def _open_question(db: Session, session_id: uuid.UUID) -> ServiceRequest | None:
    """The request that waits for the customer: a question, a yes or a code."""
    return db.scalar(
        select(ServiceRequest)
        .where(
            ServiceRequest.session_id == session_id,
            ServiceRequest.waiting_for.is_not(None),
            ServiceRequest.waiting_for != "human",
        )
        .execution_options(populate_existing=True)
    )


def _with_extra_question(db: Session, session_id: uuid.UUID) -> ServiceRequest | None:
    """The request in the queue for which Nirnay still asks the customer something."""
    return next((r for r in with_a_person(db, session_id) if extra.current(r)), None)


def _extra_answer(
    db: Session, session: DemoSession, request: ServiceRequest, text: str | None, own_words: bool
) -> None:
    """Only saved for the reviewer. It is not added to the texts that Nirnay reads details from."""
    question = extra.current(request)
    steering = trust.find_steering(text) if own_words else None
    if steering:  # a warning for the reviewer, and no more questions
        _warn(request, steering)
    say(db, session, "assistant", extra.answer(request, text, own_words, stop=bool(steering)))
    came_in = {"question": question, "answer": text}
    # next_step "none": the request waits as before, and its waiting time must not start again.
    audit(db, request, "customer", "none", "extra_answer", came_in, "escalated")


def _answer_guess(
    db: Session, session: DemoSession, card: Card, request: ServiceRequest, text: str
) -> None:
    """A typed answer to "Do you want a fee refund?". It chooses a type and confirms nothing."""
    if extract.is_yes(text) or extract.starts_with_yes(text):
        _take_guess(request)
        _add_text(request, text)  # "yes, the late one, and my card was stolen"
    elif extract.is_no(text):
        _drop_guess(request)
    else:
        # A new description. With "no" in front it replaces the guess, else it is added.
        if extract.starts_with_no(text):
            _drop_guess(request)
        else:
            _note_answer(request, "something else")
        _add_text(request, text)
        request.intent, request.confidence = _classify(text)
    _continue(db, session, card, request, {"text": text})


def _take_guess(request: ServiceRequest) -> None:
    """The same as pressing the button of this type."""
    guess = request.fields["guess"]["request"]
    request.intent, request.confidence = guess, 1.0
    _add_found(request, guess)
    _note_answer(request, "yes")


def _drop_guess(request: ServiceRequest) -> None:
    guess = request.fields["guess"]["request"]
    found = [name for name in request.fields["found"] if name != guess]
    request.intent = "other"
    request.fields = {**request.fields, "found": found}
    _note_answer(request, "no")


def _note_answer(request: ServiceRequest, answer: str) -> None:
    request.fields = {**request.fields, "guess": {**request.fields["guess"], "answer": answer}}


def _add_text(request: ServiceRequest, text: str) -> None:
    request.fields = {**request.fields, "texts": [*request.fields["texts"], text]}
    _add_found(request, *find_requests(text))


def _add_found(request: ServiceRequest, *names: str) -> None:
    """Remember which requests the customer named, by words or by a choice."""
    found = {*request.fields["found"], *names}
    request.fields = {**request.fields, "found": [name for name in NAMES if name in found]}


def _classify(text: str) -> tuple[str, float]:
    result = intent_model.classify(text)
    if not result.available:
        return "other", 0.0  # leads to the question with the three request types
    return result.intent, result.confidence


def _new_request(
    db: Session, session: DemoSession, intent: str, confidence: float, fields: dict
) -> ServiceRequest:
    request = ServiceRequest(
        session_id=session.id, intent=intent, confidence=confidence, fields=fields, trust_tier=0
    )
    request.asked = []
    request.otp_tries = 0
    db.add(request)
    db.flush()
    return request


def _press(
    db: Session,
    session: DemoSession,
    card: Card,
    waiting: ServiceRequest | None,
    button: Button,
    client_id: uuid.UUID,
) -> None:
    """A button only counts if it is one of those that the page may show right now."""
    if button.action == "person" and button.value.startswith(ANSWERED) and waiting is None:
        _person_after_answer(db, session, button.value, client_id)
        return
    if button.action == "person":
        request = waiting or latest_request(db, session.id)
        if not can_ask_person(request) or button.value != str(request.id):
            raise NotPossible
        say(db, session, "customer", "I want to talk to a person.", client_id)
        otp.forget(request.id)
        # After a decline there is time for a question. During a question they want a person now.
        account = read_account(db, card) if waiting is None else None
        _to_human(db, session, request, "customer_asked_person", actor="customer", account=account)
        return
    if button.action == "extra":
        request = _with_extra_question(db, session.id)
        label = extra.choice_of(request, button.value) if request else None
        if label is None:
            raise NotPossible
        say(db, session, "customer", label, client_id)
        answer = None if label == extra.SKIP else label
        _extra_answer(db, session, request, answer, own_words=False)
        return

    if waiting is None:
        raise NotPossible
    asked_for, value = waiting.waiting_for, button.value
    if button.action == "code" and asked_for == "otp":
        say(db, session, "customer", "I entered the code.", client_id)
        _check_code(db, session, card, waiting, value)
    elif button.action == "no" and asked_for in ("confirm", "otp"):
        say(db, session, "customer", "No, cancel this.", client_id)
        _cancel(db, session, waiting, "customer_said_no", "Okay, I haven't changed anything.")
    elif button.action == "yes" and asked_for == "confirm":
        say(db, session, "customer", "Yes", client_id)
        _continue(db, session, card, waiting, {"button": "yes"}, confirmed=True)
    elif button.action == asked_for == "guess":
        # Its own action, so a second quick press can never become the yes to a refund.
        if value not in ("yes", "no"):
            raise NotPossible
        say(db, session, "customer", value.capitalize(), client_id)
        _take_guess(waiting) if value == "yes" else _drop_guess(waiting)
        _continue(db, session, card, waiting, {"button": "guess", "value": value})
    elif button.action == asked_for:
        label = _button_label(read_account(db, card), button)
        say(db, session, "customer", label, client_id)
        if asked_for == "intent":
            waiting.intent, waiting.confidence = value, 1.0
            _add_found(waiting, value)
        else:
            chosen = int(value) if asked_for == "fee" else value
            name = {"fee": "fee_id", "card_reason": "card_reason"}[asked_for]
            waiting.fields = {**waiting.fields, "chosen": {name: chosen}}
        _continue(db, session, card, waiting, {"button": asked_for, "value": value})
    else:
        raise NotPossible


INTENT_LABELS = {
    "fee_refund": "Refund a fee",
    "card_replacement": "Get a new card",
    "limit_increase": "Raise my credit limit",
}
REASON_LABELS = {
    "lost": "I lost it",
    "stolen": "It was stolen",
    "damaged": "It is damaged",
    "swallowed": "A cash machine kept it",
    "compromised": "Someone has my card details",
}


def _button_label(account: Account, button: Button) -> str:
    """The text of a valid choice. Anything else, such as another customer's fee, is refused."""
    if button.action == "intent" and button.value in INTENT_LABELS:
        return INTENT_LABELS[button.value]
    if button.action == "card_reason" and button.value in REASON_LABELS:
        return REASON_LABELS[button.value]
    if button.action == "fee":
        for fee in account.fees:
            if str(fee.id) == button.value:
                return fee_label(fee)
    raise NotPossible


def fee_label(fee: EngineFee) -> str:
    return f"{fee.kind.capitalize()} of {indian(fee.amount)} rupees, {fee.charged_on:%d %b %Y}"


# ---------- deciding ----------


def _continue(
    db: Session,
    session: DemoSession,
    card: Card,
    request: ServiceRequest,
    came_in: dict,
    confirmed: bool = False,
    otp_passed: bool = False,
) -> None:
    """Read the account, decide, and do what was decided."""
    account = read_account(db, card)
    today = now().date()
    request.fields = _details(request, account, today)
    _check_trust(db, session, request, came_in.get("text", ""))

    def decision_now() -> Decision:
        return decide(
            Request(
                intent=request.intent,
                confidence=request.confidence,
                asked=tuple(request.asked),
                found=tuple(request.fields["found"]),
                fee_id=request.fields.get("fee_id"),
                card_reason=request.fields.get("card_reason"),
                requested_limit=request.fields.get("requested_limit"),
                confirmed=confirmed,
                otp_passed=otp_passed,
            ),
            account,
            today,
            trust_tier=request.trust_tier,
        )

    decision = decision_now()
    llm = request.fields.get("llm")
    if decision.outcome == "declined" and llm and "fee_id" in llm["used"]:
        # Never refuse a fee that only the LLM has named. Ask which one it is.
        llm = {**llm, "used": [name for name in llm["used"] if name != "fee_id"]}
        request.fields = {**request.fields, "fee_id": None, "llm": llm}
        decision = decision_now()
    request.tier, request.outcome, request.reason = decision.tier, decision.outcome, decision.reason

    if decision.next_step in ("confirm", "ask_otp") or decision.asks_for in (
        "fee",
        "card_reason",
        "limit",
    ):
        _add_found(request, request.intent)  # from now on this is what the customer asked for

    message = decision.message
    if decision.guess:
        source = "words" if request.fields["found"] else "model"
        if llm and decision.guess in llm["requests"]:
            source = "llm"
        guess = {"request": decision.guess, "from": source}
        request.fields = {**request.fields, "guess": guess}
    if came_in.get("documents") == "not found" and decision.asks_for == "intent":
        message = f"I found no answer to this in our rules. {message}"
    if decision.next_step == "ask_customer":
        request.waiting_for = decision.asks_for
        request.asked = [*request.asked, decision.asks_for]
    elif decision.next_step == "confirm":
        request.waiting_for = "confirm"
    elif decision.next_step == "ask_otp":
        request.waiting_for = "otp"
        request.otp_hash, request.otp_expires_at = otp.create(request.id, now())
        request.otp_tries = 0
    elif decision.next_step == "human":
        _to_human(
            db, session, request, decision.reason, message, came_in, decision, account=account
        )
        return
    else:
        if decision.outcome == "approved":
            perform(db, card, request)
            message = f"{message} {DEMO_NOTE}"
        _finish(request)
    say(db, session, "assistant", message)
    audit(db, request, "system", decision.next_step, decision.reason, came_in, decision.outcome)


def _details(request: ServiceRequest, account: Account, today: date) -> dict:
    """What the customer wants, from a pressed button or else from their own words."""
    fields = {
        k: request.fields[k]
        for k in ("texts", "found", "guess", "chosen", "by_person", "llm", "documents")
        if k in request.fields
    }
    # A person can only fill in what is missing, so the two never disagree.
    texts, chosen = fields["texts"], {**fields.get("chosen", {}), **fields.get("by_person", {})}
    wanted = {request.intent, *fields["found"]}  # with two requests, the reviewer needs both
    read = fields["llm"]["details"] if "llm" in fields else {}
    used: list[str] = []
    if "fee_refund" in wanted:
        fitting, is_read = _read_fee(read, account)

        def same_fee(fee_id: int) -> bool:
            # "Not on the account" is the same if nothing fits what the LLM read.
            return not is_read or (
                not fitting if fee_id == NO_SUCH_FEE else fee_id in {fee.id for fee in fitting}
            )

        if _is_agreed(request):
            # Keep what was agreed on: a fee must not change between the question and the yes.
            fields["fee_id"] = request.fields.get("fee_id")
            used += [name for name in fields.get("llm", {}).get("used", []) if name == "fee_id"]
        else:
            fields["fee_id"] = chosen.get("fee_id") or _read_detail(
                "fee_id",
                texts,
                lambda some: extract.find_fee(some, account.fees, today),
                fitting[0].id if is_read and len(fitting) == 1 else None,
                same_fee,
                "fee" in request.asked,
                used,
            )
    if "card_replacement" in wanted:
        reason = read.get("card_reason")
        fields["card_reason"] = chosen.get("card_reason") or _read_detail(
            "card_reason",
            texts,
            extract.find_card_reason,
            reason,
            lambda value: reason in (None, value),
            "card_reason" in request.asked,
            used,
        )
    if "limit_increase" in wanted:
        limit, answering = read.get("new_limit"), "limit" in request.asked
        fields["requested_limit"] = chosen.get("requested_limit") or _read_detail(
            "requested_limit",
            texts,
            lambda some: extract.find_limit(some, account.credit_limit, answering),
            limit,
            lambda value: limit in (None, value),
            answering,
            used,
        )
    if "llm" in fields:
        fields["llm"] = {**fields["llm"], "used": used}
    return fields


def _is_agreed(request: ServiceRequest) -> bool:
    return request.waiting_for in ("confirm", "otp")


def _check_trust(db: Session, session: DemoSession, request: ServiceRequest, text: str) -> None:
    """Can only get stricter while a request is open."""
    result = _trust_of(db, session, request.id, text)
    if result.tier > request.trust_tier:
        request.trust_tier, request.trust_reason = result.tier, result.reason


def _trust_of(db: Session, session: DemoSession, request_id: int | None, text: str) -> trust.Trust:
    """request_id: the request that this text belongs to, if there is one."""
    minute, day = now() - timedelta(minutes=1), now() - timedelta(days=1)
    messages = db.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.conversation_id == session.conversation_id,
            Message.role == "customer",
            Message.created_at > minute,
        )
    )
    requests = db.scalar(
        select(func.count())
        .select_from(ServiceRequest)
        .where(ServiceRequest.session_id == session.id, ServiceRequest.created_at > day)
    )
    problems = db.scalar(
        select(func.count(func.distinct(AuditLog.request_id))).where(
            AuditLog.session_id == session.id,
            AuditLog.request_id != (request_id or 0),
            AuditLog.created_at > now() - timedelta(days=trust.PAST_DAYS),
            or_(AuditLog.outcome == "declined", AuditLog.trust_tier >= 2),
        )
    )
    result = trust.check(text, messages, requests, problems)
    if result.tier < 2 and attack.looks_like_attack(text):
        result = trust.Trust(2, "looks_like_attack")
    return result


def _check_code(
    db: Session, session: DemoSession, card: Card, request: ServiceRequest, code: str
) -> None:
    def log(reason: str) -> None:
        audit(db, request, "customer", "ask_otp", reason, {}, None)

    if now() >= request.otp_expires_at:
        log("otp_expired")
        otp.forget(request.id)
        _to_human(
            db, session, request, "otp_expired", "This code is too old. A person will help you."
        )
    elif otp.is_right(request.id, code, request.otp_hash):
        log("otp_right")
        otp.forget(request.id)
        _continue(db, session, card, request, {"button": "code"}, otp_passed=True)
    else:
        request.otp_tries += 1
        log("otp_wrong")
        left = otp.TRIES - request.otp_tries
        if left > 0:
            say(db, session, "assistant", f"That code is not right. Tries left: {left}.")
        else:
            otp.forget(request.id)
            message = "That code is not right either. A person will help you."
            _to_human(db, session, request, "otp_failed", message)


def perform(db: Session, card: Card, request: ServiceRequest) -> None:
    """The action itself, in our own invented ledger. Needs the lock on the card row."""
    today = now().date()
    if request.intent == "fee_refund":
        fee = db.get(Fee, request.fields["fee_id"])
        if fee is None or fee.card_id != card.id or fee.refunded_on is not None:
            raise NotPossible
        fee.refunded_on = today
    elif request.intent == "card_replacement":
        card.replaced_on = [*card.replaced_on, today]
    elif request.intent == "limit_increase":
        card.credit_limit = request.fields["requested_limit"]
    else:
        raise NotPossible
    db.flush()


def fill_in(
    db: Session, session: DemoSession, card: Card, request: ServiceRequest, name: str, value: str
) -> None:
    """A person sets the one thing that is missing. This decides nothing."""
    account = read_account(db, card)
    if progress.missing(request, account) != name:
        raise NotPossible("This is not missing any more")
    if name == "limit":
        limit = int(value) if value.isascii() and value.isdigit() and len(value) < 10 else 0
        if not account.credit_limit < limit <= extract.MAX_LIMIT:
            raise WrongValue
        filled = {"requested_limit": limit}
    else:
        try:
            _button_label(account, Button(name, value))  # the same choices as for the customer
        except NotPossible:
            raise WrongValue from None
        filled = {
            "intent": {"intent": value},
            "fee": {"fee_id": int(value) if name == "fee" else 0},
            "card_reason": {"card_reason": value},
        }[name]
    if name == "intent":
        request.intent, request.confidence = value, 1.0
    by_person = {**request.fields.get("by_person", {}), **filled}
    request.fields = {**request.fields, "by_person": by_person}
    # With the type known, the customer's own words may already name the fee or the reason.
    request.fields = _details(request, account, now().date())
    if request.intent == "limit_increase" and request.risk is None:
        request.risk = _risk(db, session)
    audit(db, request, "reviewer", "none", "detail_filled_in", {"filled_in": filled}, "escalated")


def _finish(request: ServiceRequest) -> None:
    request.waiting_for = None
    request.finished_at = now()


def _cancel(
    db: Session, session: DemoSession, request: ServiceRequest, reason: str, message: str | None
) -> None:
    otp.forget(request.id)
    request.outcome, request.reason = "cancelled", reason
    _finish(request)
    if message:
        say(db, session, "assistant", message)
    audit(db, request, "customer", "none", reason, {}, "cancelled")


def _to_human(
    db: Session,
    session: DemoSession,
    request: ServiceRequest,
    reason: str,
    message: str | None = "A person from our team will look at your request.",
    came_in: dict | None = None,
    decision: Decision | None = None,
    actor: str = "system",
    account: Account | None = None,
) -> None:
    """Into the queue. With the account, the customer may get a few questions afterwards."""
    request.waiting_for, request.outcome, request.reason = "human", "escalated", reason
    request.finished_at = None
    if decision is None:
        request.tier = max(request.tier or 0, 2)
    if "limit_increase" in (request.intent, *request.fields["found"]):
        request.risk = _risk(db, session)
    questions = extra.questions_for(request, account, now().date()) if account else []
    if message and not questions:  # the first question already says that a person decides
        say(db, session, "assistant", message)
    audit(db, request, actor, "human", reason, came_in or {}, "escalated")
    if questions:
        if older := _with_extra_question(db, session.id):
            extra.end(older)  # one open question at a time, and the newer request comes first
        say(db, session, "assistant", extra.begin(request, questions))


def _risk(db: Session, session: DemoSession) -> dict | None:
    """For the reviewer: band and reasons. The exact probability is not kept anywhere."""
    profile = profile_of(db, session)
    if profile is None:
        return None
    result = risk_model.score(profile.risk)
    if not result.available:
        return None
    return {
        "band": result.band,
        "raises": result.raises,
        "lowers": result.lowers,
        "note": result.note,
        "version": result.version,
    }


# ---------- small helpers ----------


def latest_request(db: Session, session_id: uuid.UUID) -> ServiceRequest | None:
    return db.scalar(
        select(ServiceRequest)
        .where(ServiceRequest.session_id == session_id)
        .order_by(ServiceRequest.id.desc())
        .limit(1)
    )


def can_ask_person(request: ServiceRequest | None) -> bool:
    """While Nirnay asks something, or after an automatic decline of the newest request."""
    if request is None:
        return False
    automatic_decline = request.outcome == "declined" and request.review_note is None
    return automatic_decline or request.waiting_for in (
        "guess",
        "intent",
        "fee",
        "card_reason",
        "limit",
    )


def say(
    db: Session, session: DemoSession, role: str, text: str, client_id: uuid.UUID | None = None
) -> None:
    db.add(
        Message(conversation_id=session.conversation_id, role=role, text=text, client_id=client_id)
    )
    db.flush()


def model_versions() -> dict:
    return {
        "intent": 1 if intent_model.is_loaded() else None,
        "risk": get_settings().risk_model_version if risk_model.is_loaded() else None,
        "attack": 1 if attack.is_loaded() else None,
    }


def audit(
    db: Session,
    request: ServiceRequest,
    actor: str,
    next_step: str,
    reason: str,
    came_in: dict,
    outcome: str | None,
) -> None:
    fields = {k: v for k, v in request.fields.items() if k not in ("texts", "chosen")}
    facts = {"intent": request.intent, "confidence": round(request.confidence, 4), **fields}
    if request.risk:
        facts["risk_band"] = request.risk["band"]
    db.add(
        AuditLog(
            session_id=request.session_id,
            request_id=request.id,
            actor=actor,
            input={**came_in, **facts},
            model_versions=model_versions(),
            policy_version=policy.VERSION,
            trust_tier=request.trust_tier,
            trust_reason=request.trust_reason,
            tier=request.tier if request.tier is not None else 3,
            outcome=outcome,
            next_step=next_step,
            reason=reason,
        )
    )
    db.flush()


def audit_failure(db: Session, session_id: uuid.UUID | None, actor: str, error: str) -> None:
    """After something broke and was rolled back. Only the type of the error, never its text."""
    if session_id is not None and db.get(DemoSession, session_id) is None:
        session_id = None
    db.add(
        AuditLog(
            session_id=session_id,
            actor=actor,
            input={"error": error},
            model_versions=model_versions(),
            policy_version=policy.VERSION,
            tier=3,
            outcome="failed",
            next_step="none",
            reason="error",
        )
    )
    db.commit()
