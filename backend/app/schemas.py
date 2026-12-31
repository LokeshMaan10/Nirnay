"""Request and response shapes. FastAPI validates against these automatically."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app import custom


def _no_nul(text: str) -> str:
    if "\x00" in text:
        raise ValueError("The text contains a character that can't be saved")
    return text


MessageText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2000),
    AfterValidator(_no_nul),
]
# What a person writes in the chat. Shorter, else the same checks.
PersonText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1000),
    AfterValidator(_no_nul),
]
CustomerId = Annotated[int, Field(ge=1, le=2_147_483_647)]  # what the database column can hold


ShortText = Annotated[str, StringConstraints(max_length=40), AfterValidator(_no_nul)]


class CustomCustomer(BaseModel):
    """Only the choices of app/custom.py. There is no free text about a customer."""

    model_config = ConfigDict(extra="forbid", strict=True)

    credit_limit: int
    status: str
    fee: str
    amount: int | None = None  # only with a fee
    charged: int | None = None
    refunded: int
    address_changed: int
    new_cards: int
    money: str

    @model_validator(mode="after")
    def only_the_choices(self):
        if problem := custom.problem(self.model_dump()):
            raise ValueError(problem)
        return self


class SessionRequest(BaseModel):
    """One of the demo customers, or a customer that the visitor has built."""

    customer_id: CustomerId | None = None
    custom: CustomCustomer | None = None

    @model_validator(mode="after")
    def one_of_both(self):
        if (self.customer_id is None) == (self.custom is None):
            raise ValueError("Send a customer_id or a custom customer")
        return self


class OptionView(BaseModel):
    value: str | int
    label: str


class ChoiceView(BaseModel):
    name: str
    label: str
    needs_fee: bool
    options: list[OptionView]  # the first one is the default


class ButtonPress(BaseModel):
    action: Literal["guess", "intent", "fee", "card_reason", "yes", "no", "code", "person", "extra"]
    value: ShortText = ""


class ChatRequest(BaseModel):
    """Either a text or a button. The same client_id again is handled only once."""

    session_id: uuid.UUID
    client_id: uuid.UUID
    text: MessageText | None = None
    button: ButtonPress | None = None

    @model_validator(mode="after")
    def one_of_both(self):
        if (self.text is None) == (self.button is None):
            raise ValueError("Send a text or a button")
        return self


class FeeView(BaseModel):
    label: str
    refunded: bool


class CardView(BaseModel):
    status: str
    credit_limit: int
    fees: list[FeeView]


class PassageView(BaseModel):
    document: str  # nirnay or rbi
    place: str
    title: str
    text: str


class InfoView(BaseModel):
    """Only for an answer from the documents: the rules it is based on, word for word."""

    by_model: bool  # a language model wrote the sentences, and the page must say so
    passages: list[PassageView]


class MessageView(BaseModel):
    id: int
    role: str
    text: str
    info: InfoView | None = None


class ButtonView(BaseModel):
    action: str
    value: str
    label: str


class PromptView(BaseModel):
    kind: str  # guess, intent, fee, card_reason, limit, confirm, otp, declined or answered
    buttons: list[ButtonView]
    demo_sms: str | None = None  # the mock one-time code: this demo sends no real SMS


class ExtraView(BaseModel):
    """An open question for the person who decides. The request is in the queue already."""

    question: str
    number: int
    of: int
    buttons: list[ButtonView]  # the last one skips the question


class StepView(BaseModel):
    label: str
    state: Literal["done", "now", "todo", "missed", "ended"]  # only done has a tick


class EndingView(BaseModel):
    title: str  # what the request was about
    text: str  # done, refused, closed by a person ...


class ChatsLeft(BaseModel):
    """left is 0 and minutes is empty: the limit per day for everybody is reached."""

    left: int
    of: int
    minutes: int | None  # until the next new chat is free, only when none is left


class SessionResponse(BaseModel):
    session_id: uuid.UUID
    customer: str
    card: CardView
    messages: list[MessageView]
    prompt: PromptView | None
    waiting_for_person: list[str]
    progress: list[StepView]  # of the newest request
    ending: EndingView | None
    person_here: bool  # a person answers, and Nirnay is silent
    extra: ExtraView | None  # not part of prompt, because the request itself waits for a person
    reader_on: bool  # new requests are sent to a language model, and the page must say so


# ---------- reviewer page ----------


class LoginRequest(BaseModel):
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class LoginResponse(BaseModel):
    token: str
    expires_at: int


class QueueItem(BaseModel):
    id: int
    title: str
    why: str
    customer: str
    band: str | None
    created_at: datetime
    waiting_since: datetime
    person_here: bool  # somebody has taken over this chat


class Stats(BaseModel):
    """Activity on the demo site. These are not test results."""

    waiting: int
    oldest_waiting_since: datetime | None
    decided_by_person: int
    without_person: int  # of "handled"
    handled: int


class RuleQuestion(BaseModel):
    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
        AfterValidator(_no_nul),
    ]


class RulesFound(BaseModel):
    """Rules word for word, never advice. is_found false: probably nothing answers the question."""

    is_found: bool
    passages: list[PassageView]
    can_write: bool  # may the page offer a short answer by the language model?


class ShortAnswer(BaseModel):
    """text: written by a language model from the passages. Empty: there is no usable answer."""

    text: str | None


class FactView(BaseModel):
    label: str
    value: str
    share: float | None = None  # for a bar: 0.9 is 90%


class LimitChange(BaseModel):
    text: str  # 40,000 → 90,000 rupees
    times: str  # 2.25 times as high


class CheckView(BaseModel):
    """One rule of the bank with the real values."""

    state: Literal["ok", "person", "against", "unknown"]
    text: str
    rules: list[PassageView] = []  # from a fixed table. Empty for older decisions


class AnswerView(BaseModel):
    """What the customer says about a question. Nobody has checked it."""

    question: str
    answer: str | None
    state: Literal["answered", "own_words", "skipped", "open", "none"]


class HistoryView(BaseModel):
    id: int
    title: str
    outcome: str
    created_at: datetime


DeclineReason = Literal[
    "fee_correct",
    "fee_too_old",
    "fee_refund_used",
    "card_not_needed",
    "not_confirmed",
    "limit_income",
    "limit_recent",
    "other",
]


class DeclineView(BaseModel):
    key: DeclineReason
    message: str  # exactly what the customer will read


class RiskView(BaseModel):
    """Band and reasons. There is no field for the probability on purpose."""

    band: str
    raises: list[str]
    lowers: list[str]
    note: str | None


class AuditView(BaseModel):
    created_at: datetime
    actor: str
    reason: str
    next_step: str
    outcome: str | None
    tier: int
    trust_reason: str | None
    note: str | None


class MissingView(BaseModel):
    """Something that the reviewer can fill in: one of the options, or a new limit."""

    name: Literal["intent", "fee", "card_reason", "limit"]
    question: str
    options: list[OptionView]
    above: int | None = None
    at_most: int | None = None


class FillIn(BaseModel):
    name: Literal["intent", "fee", "card_reason", "limit"]
    value: ShortText


class ChatChange(BaseModel):
    action: Literal["take_over", "give_back"]


class PersonMessage(BaseModel):
    text: PersonText
    client_id: uuid.UUID


class ReviewDetail(BaseModel):
    id: int
    title: str
    why: str
    customer: str
    card: CardView
    address_changed_on: date | None
    replaced_on: list[date]
    messages: list[MessageView]
    person_here: bool
    action: str | None  # what "approve" would do
    obstacle: str | None  # why that is not possible any more
    buttons: list[str]  # approve and decline, or close, or nothing when it is finished
    missing: MissingView | None
    limit_change: LimitChange | None
    summary: list[FactView]  # for a finished request: as it was when the reviewer decided
    checks: list[CheckView]
    to_check: list[str]
    says: list[AnswerView]
    history: list[HistoryView]
    decline_reasons: list[DeclineView]
    is_limit_increase: bool
    risk: RiskView | None
    support_line: str | None
    outcome: str | None
    audit: list[AuditView]


class ReviewAction(BaseModel):
    action: Literal["approve", "decline", "close"]
    note: MessageText  # private, never shown to the customer
    decline_reason: DeclineReason | None = None

    @model_validator(mode="after")
    def _reason_only_with_decline(self):
        if (self.action == "decline") != (self.decline_reason is not None):
            raise ValueError("A reason is needed to decline, and only then")
        return self


class CustomerResponse(BaseModel):
    # Lets FastAPI build this from a Customer row. Only these two fields leave the API.
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str


class HealthResponse(BaseModel):
    status: str
    db: str
    models: dict[str, str]
    reader: str  # on or off
    answers: str  # on or off: may the language model write answers about the rules?
    agent: str  # langgraph or off: who runs the steps of a message. Both do the same
    memory_mb: dict[str, int]  # now and peak; empty on a system that doesn't say it
