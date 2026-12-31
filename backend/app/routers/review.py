import logging
import time
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app import answers, limits, review, search, service
from app.db import get_db
from app.models import ServiceRequest
from app.schemas import (
    ChatChange,
    FillIn,
    LoginRequest,
    LoginResponse,
    PersonMessage,
    QueueItem,
    ReviewAction,
    ReviewDetail,
    RuleQuestion,
    RulesFound,
    ShortAnswer,
    Stats,
)

log = logging.getLogger("uvicorn.error")


def page_is_on() -> None:
    if not review.is_on():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The reviewer page is off")


def signed_in(authorization: Annotated[str, Header()] = "") -> None:
    page_is_on()
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not review.is_token(token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in")


router = APIRouter(prefix="/review")


@router.post("/login", response_model=LoginResponse, dependencies=[Depends(page_is_on)])
def login(body: LoginRequest) -> LoginResponse:
    # Everybody shares this limit, so changing the address does not give more tries.
    if limits.wrong_passwords.is_full("all"):
        raise limits.too_many()
    if not review.is_password(body.password):
        limits.wrong_passwords.add("all")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong password")
    return LoginResponse(
        token=review.make_token(), expires_at=int(time.time()) + review.TOKEN_SECONDS
    )


@router.get("/queue", response_model=list[QueueItem], dependencies=[Depends(signed_in)])
def queue(db: Session = Depends(get_db)) -> list[QueueItem]:  # noqa: B008
    return review.queue(db)


@router.get("/stats", response_model=Stats, dependencies=[Depends(signed_in)])
def stats(db: Session = Depends(get_db)) -> Stats:  # noqa: B008
    return review.stats(db)


@router.post("/rules", response_model=RulesFound, dependencies=[Depends(signed_in)])
def rules(body: RuleQuestion) -> RulesFound:
    """Search the policy and the RBI rules. It knows nothing about any customer or request."""
    found = search.search(body.question, first=3)
    return RulesFound(
        is_found=found.is_found,
        passages=[vars(p) for p in found.passages],
        can_write=answers.can_write(),
    )


@router.post("/rules/answer", response_model=ShortAnswer, dependencies=[Depends(signed_in)])
def rules_answer(body: RuleQuestion, db: Session = Depends(get_db)) -> ShortAnswer:  # noqa: B008
    """Only on a click. The language model gets the question and the passages, nothing else."""
    return ShortAnswer(text=answers.for_reviewer(db, body.question))


@router.get("/requests/{request_id}", response_model=ReviewDetail)
def show(
    request_id: int,
    _: None = Depends(signed_in),
    db: Session = Depends(get_db),  # noqa: B008
) -> ReviewDetail:
    return review.detail(db, _in_range(request_id))


@router.post("/requests/{request_id}", response_model=ReviewDetail)
def act(
    request_id: int,
    body: ReviewAction,
    _: None = Depends(signed_in),
    db: Session = Depends(get_db),  # noqa: B008
) -> ReviewDetail:
    return _change(
        db,
        request_id,
        lambda: review.act(db, request_id, body.action, body.note, body.decline_reason),
    )


@router.post("/requests/{request_id}/details", response_model=ReviewDetail)
def fill_in(
    request_id: int,
    body: FillIn,
    _: None = Depends(signed_in),
    db: Session = Depends(get_db),  # noqa: B008
) -> ReviewDetail:
    """Something that is missing. This decides nothing."""
    return _change(db, request_id, lambda: review.fill_in(db, request_id, body.name, body.value))


@router.post("/requests/{request_id}/chat", response_model=ReviewDetail)
def change_chat(
    request_id: int,
    body: ChatChange,
    _: None = Depends(signed_in),
    db: Session = Depends(get_db),  # noqa: B008
) -> ReviewDetail:
    """A person takes over the chat of this request, or gives it back to Nirnay."""
    return _change(db, request_id, lambda: review.change_chat(db, request_id, body.action))


@router.post("/requests/{request_id}/messages", response_model=ReviewDetail)
def write(
    request_id: int,
    body: PersonMessage,
    _: None = Depends(signed_in),
    db: Session = Depends(get_db),  # noqa: B008
) -> ReviewDetail:
    """The customer reads this. Words approve and change nothing."""
    return _change(db, request_id, lambda: review.write(db, request_id, body.text, body.client_id))


def _change(db: Session, request_id: int, step: Callable[[], None]) -> ReviewDetail:
    """Everything that a step causes is saved together, or not at all."""
    _in_range(request_id)
    try:
        step()
        db.commit()
    except (review.WrongReason, service.WrongValue):
        db.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "This does not fit the request"
        ) from None
    except (service.NotFound, service.NotPossible):
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        log.error("A review action failed: %s", type(exc).__name__)
        try:
            request = db.get(ServiceRequest, request_id)
            service.audit_failure(db, request.session_id, "reviewer", type(exc).__name__)
        except Exception:
            log.error("The failure could not be saved in the audit log")
        raise
    return review.detail(db, request_id)


def _in_range(request_id: int) -> int:
    if not 0 < request_id < 2**63:
        raise service.NotFound
    return request_id
