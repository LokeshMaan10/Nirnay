"""Request and response shapes. FastAPI validates against these automatically."""

import uuid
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
    action: Literal["intent", "fee", "card_reason", "yes", "no", "code", "person"]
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
    kind: str  # intent, fee, card_reason, limit, confirm, otp or declined
    buttons: list[ButtonView]
    demo_sms: str | None = None  # the mock one-time code: this demo sends no real SMS


class SessionResponse(BaseModel):
    session_id: uuid.UUID
    customer: str
    card: CardView
    messages: list[MessageView]
    prompt: PromptView | None
    waiting_for_person: list[str]


class CustomerResponse(BaseModel):
    # Lets FastAPI build this from a Customer row. Only these two fields leave the API.
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str


class HealthResponse(BaseModel):
    status: str
    db: str
    models: dict[str, str]
