"""The Phase 5 tables. Invented rows only. Every test is rolled back, so nothing stays:
the audit log refuses deletes, also from the tests."""

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import AuditLog, Card, Conversation, Customer, DemoSession, Fee, ServiceRequest

pytestmark = pytest.mark.db


@pytest.fixture
def db():
    with Session(get_engine()) as session:
        yield session
        session.rollback()


@pytest.fixture
def session_id(db):
    customer = Customer(label="placeholder", is_placeholder=True)
    db.add(customer)
    db.flush()
    conversation = Conversation(customer_id=customer.id)
    db.add(conversation)
    db.flush()
    demo = DemoSession(customer_id=customer.id, conversation_id=conversation.id)
    db.add(demo)
    db.flush()
    return demo.id


def request_row(session_id, **changes):
    values = {"intent": "fee_refund", "confidence": 0.9, "fields": {"fee_id": 1}, "trust_tier": 0}
    return ServiceRequest(session_id=session_id, **{**values, **changes})


@pytest.fixture
def request_id(db, session_id):
    request = request_row(session_id)
    db.add(request)
    db.flush()
    return request.id


def audit_row(**changes):
    values = {
        "actor": "system",
        "input": {"text": "placeholder"},
        "model_versions": {"intent": 1, "risk": 2, "attack": 1},
        "policy_version": "1.0",
        "tier": 0,
        "outcome": "approved",
        "next_step": "act",
        "reason": "fee_small",
    }
    return AuditLog(**{**values, **changes})


def test_audit_row_is_saved(db, request_id):
    row = audit_row(request_id=request_id)
    db.add(row)
    db.flush()
    db.refresh(row)
    assert row.id and row.created_at and row.input == {"text": "placeholder"}


def test_a_failure_without_a_request_can_be_logged(db):
    db.add(audit_row(tier=3, outcome="failed", next_step="none", reason="error"))
    db.flush()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET outcome = 'declined'",
        "UPDATE audit_log SET reason = 'x' WHERE id = :id",
        "DELETE FROM audit_log WHERE id = :id",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ],
)
def test_audit_log_can_not_be_changed(db, request_id, statement):
    row = audit_row(request_id=request_id)
    db.add(row)
    db.flush()
    values = {"id": row.id} if ":id" in statement else {}
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text(statement), values)


def test_a_logged_request_can_not_be_deleted(db, request_id):
    db.add(audit_row(request_id=request_id))
    db.flush()
    with pytest.raises(IntegrityError):
        db.execute(text("DELETE FROM service_requests WHERE id = :id"), {"id": request_id})


@pytest.mark.parametrize(
    "changes",
    [
        {"tier": 4},
        {"outcome": "maybe"},
        {"next_step": "guess"},
        {"actor": "nobody"},
        {"outcome": None},  # only allowed while waiting for a yes or the OTP
        {"policy_version": None},
    ],
)
def test_impossible_audit_rows_are_refused(db, changes):
    db.add(audit_row(**changes))
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.parametrize("next_step", ["confirm", "ask_otp"])
def test_waiting_for_the_customer_can_be_logged(db, next_step):
    db.add(audit_row(outcome=None, next_step=next_step))
    db.flush()


def test_ledger_keeps_whole_rupees_and_refuses_impossible_fees(db, session_id):
    card = Card(
        session_id=session_id,
        status="active",
        credit_limit=50_000,
        replaced_on=[date(2026, 1, 1)],
    )
    db.add(card)
    db.flush()
    fee = Fee(card_id=card.id, kind="late fee", amount=500, charged_on=date(2026, 6, 1))
    db.add(fee)
    db.flush()
    db.refresh(fee)
    db.refresh(card)
    assert type(fee.amount) is int and fee.amount == 500
    assert card.replaced_on == [date(2026, 1, 1)]
    db.add(Fee(card_id=card.id, kind="late fee", amount=0, charged_on=date(2026, 6, 1)))
    with pytest.raises(IntegrityError):
        db.flush()


def test_a_session_has_one_card(db, session_id):
    for _ in range(2):
        db.add(Card(session_id=session_id, status="active", credit_limit=1))
    with pytest.raises(IntegrityError):
        db.flush()


def test_the_customer_is_asked_about_one_request_at_a_time(db, session_id):
    for waiting_for in ("human", "human", None, "otp"):  # these can exist side by side
        db.add(request_row(session_id, waiting_for=waiting_for))
    db.flush()
    db.add(request_row(session_id, waiting_for="fee"))
    with pytest.raises(IntegrityError):
        db.flush()


def test_money_columns_are_not_floats(db):
    query = text(
        "SELECT data_type FROM information_schema.columns WHERE (table_name, column_name) "
        "IN (('fees', 'amount'), ('cards', 'credit_limit'))"
    )
    assert db.execute(query).scalars().all() == ["integer", "integer"]
