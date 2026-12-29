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


def _no_nul(text: str) -> str:
    if "\x00" in text:
        raise ValueError("The text contains a character that can't be saved")
    return text


MessageText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2000),
    AfterValidator(_no_nul),
]
CustomerId = Annotated[int, Field(ge=1, le=2_147_483_647)]  # what the database column can hold


ShortText = Annotated[str, StringConstraints(max_length=40), AfterValidator(_no_nul)]


class SessionRequest(BaseModel):
    customer_id: CustomerId


class ButtonPress(BaseModel):
    action: Literal["guess", "intent", "fee", "card_reason", "yes", "no", "code", "person"]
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


class MessageView(BaseModel):
    id: int
    role: str
    text: str


class ButtonView(BaseModel):
    action: str
    value: str
    label: str


class PromptView(BaseModel):
    kind: str  # guess, intent, fee, card_reason, limit, confirm, otp or declined
    buttons: list[ButtonView]
    demo_sms: str | None = None  # the mock one-time code: this demo sends no real SMS


class SessionResponse(BaseModel):
    session_id: uuid.UUID
    customer: str
    card: CardView
    messages: list[MessageView]
    prompt: PromptView | None
    waiting_for_person: list[str]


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
    band: str | None
    created_at: datetime
    waiting_since: datetime


class FactView(BaseModel):
    label: str
    value: str


class CheckView(BaseModel):
    """One rule of the bank with the real values."""

    state: Literal["ok", "person", "against", "unknown"]
    text: str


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


class ReviewDetail(BaseModel):
    id: int
    title: str
    why: str
    customer: str
    card: CardView
    address_changed_on: date | None
    replaced_on: list[date]
    messages: list[MessageView]
    action: str | None  # what "approve" would do
    obstacle: str | None  # why that is not possible any more
    buttons: list[str]  # approve and decline, or close, or nothing when it is finished
    summary: list[FactView]  # for a finished request: as it was when the reviewer decided
    checks: list[CheckView]
    to_check: list[str]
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
