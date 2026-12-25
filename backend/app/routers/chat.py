from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Conversation, Customer, Message
from app.schemas import ChatRequest, ChatResponse

router = APIRouter()

FIXED_REPLY = "Message received. Nirnay can't act on requests yet."


@router.post("/chat", response_model=ChatResponse, status_code=status.HTTP_201_CREATED)
def chat(body: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:  # noqa: B008
    """Save the customer's message and a fixed reply. Nothing is decided yet."""
    customer = db.get(Customer, body.customer_id)
    if customer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found")

    if body.conversation_id is None:
        conversation = Conversation(customer_id=customer.id)
        db.add(conversation)
        db.flush()  # sends the INSERT so the database fills in the id
    else:
        conversation = db.get(Conversation, body.conversation_id)
        # Same answer for "does not exist" and "belongs to someone else", so
        # one customer cannot probe for another customer's conversations.
        if conversation is None or conversation.customer_id != customer.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")

    message = Message(conversation_id=conversation.id, role="customer", text=body.text)
    db.add(message)
    db.flush()
    db.refresh(message)  # reads back created_at, which the database set

    db.add(Message(conversation_id=conversation.id, role="assistant", text=FIXED_REPLY))
    db.commit()  # both rows are saved together, or neither is

    return ChatResponse(
        conversation_id=conversation.id,
        message_id=message.id,
        reply=FIXED_REPLY,
        created_at=message.created_at,
    )
