"""Request and response shapes. FastAPI validates against these automatically."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

MessageText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class ChatRequest(BaseModel):
    customer_id: int
    conversation_id: uuid.UUID | None = None
    text: MessageText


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
