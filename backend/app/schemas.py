"""Request and response shapes. FastAPI validates against these automatically."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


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


class ChatRequest(BaseModel):
    customer_id: CustomerId
    conversation_id: uuid.UUID | None = None
    text: MessageText
    client_id: uuid.UUID | None = None  # the same id again returns the first answer


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    message_id: int
    reply: str
    created_at: datetime


class CustomerResponse(BaseModel):
    # Lets FastAPI build this from a Customer row. Only these two fields leave the API.
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str


class HealthResponse(BaseModel):
    status: str
    db: str
    models: dict[str, str]
