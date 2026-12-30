import logging
import math
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import limits, service
from app.db import get_db
from app.models import DemoSession
from app.schemas import ChatRequest, ChatsLeft, SessionRequest, SessionResponse
from app.view import session_view

router = APIRouter()
log = logging.getLogger("uvicorn.error")


@router.post("/sessions", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def start(
    body: SessionRequest,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
) -> SessionResponse:
    """Give this visitor a private copy of a demo customer, or the customer they have built."""
    limits.sessions.check(limits.address(request))
    if _left_today(db) == 0:
        raise limits.too_many()
    session_id = service.start_session(
        db, body.customer_id, body.custom.model_dump() if body.custom else None
    )
    db.commit()
    return session_view(db, session_id)


def _left_today(db: Session) -> int:
    """For everybody together."""
    since = service.now() - timedelta(days=1)
    started = db.scalar(
        select(func.count()).select_from(DemoSession).where(DemoSession.created_at > since)
    )
    return max(0, limits.SESSIONS_A_DAY - started)


@router.get("/chats-left", response_model=ChatsLeft)
def chats_left(request: Request, db: Session = Depends(get_db)) -> ChatsLeft:  # noqa: B008
    """New chats for this visitor's address. The address itself is not sent back."""
    address, today = limits.address(request), _left_today(db)
    seconds = limits.sessions.next_free(address) if today else None
    return ChatsLeft(
        left=min(limits.sessions.left(address), today),
        of=limits.sessions.count,
        minutes=math.ceil(seconds / 60) if seconds is not None else None,
    )


@router.get("/sessions/{session_id}", response_model=SessionResponse)
def show(session_id: uuid.UUID, db: Session = Depends(get_db)) -> SessionResponse:  # noqa: B008
    return session_view(db, session_id)


@router.post("/chat", response_model=SessionResponse)
def chat(
    body: ChatRequest,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
) -> SessionResponse:
    """A message or a button press. Everything it causes is saved together, or not at all."""
    limits.messages.check(limits.address(request))
    button = service.Button(body.button.action, body.button.value) if body.button else None
    try:
        answer = reply = None
        if body.text is not None:  # may take seconds, so before the lock is taken
            answer = service.read_first(db, body.session_id, body.client_id, body.text)
            reply = service.answer_first(db, body.session_id, body.client_id, body.text, answer)
        service.handle(db, body.session_id, body.client_id, body.text, button, answer, reply)
        db.commit()
    except (service.NotFound, service.NotPossible):
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        _log_failure(db, body.session_id, exc)
        raise
    return session_view(db, body.session_id)


def _log_failure(db: Session, session_id: uuid.UUID, exc: Exception) -> None:
    name = type(exc).__name__
    log.error("A chat request failed: %s", name)
    try:
        service.audit_failure(db, session_id, "system", name)
    except Exception:
        log.error("The failure could not be saved in the audit log")
