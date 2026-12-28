"""The Phase 5 tables. Invented rows only. Every test is rolled back, so nothing stays:
the audit log refuses deletes, also from the tests."""

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import AuditLog, Card, Customer, Fee, ServiceRequest

pytestmark = pytest.mark.db


@pytest.fixture
def db():
    with Session(get_engine()) as session:
        yield session
        session.rollback()


@pytest.fixture
def request_id(db):
    customer = Customer(label="placeholder", is_placeholder=True)
    db.add(customer)
    db.flush()
    request = ServiceRequest(customer_id=customer.id, intent="fee_refund", fields={"fee_id": 1})
    db.add(request)
    db.flush()
    return request.id


def audit_row(**changes):
    values = {
        "input": {"text": "placeholder"},
        "model_versions": {"intent": 1, "risk": 1},
        "policy_version": "proposed-1",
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
    db.add(audit_row(tier=3, outcome="escalated", next_step="human", reason="bad_input"))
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
        {"outcome": None},  # only allowed while waiting for the OTP
        {"policy_version": None},
    ],
)
def test_impossible_audit_rows_are_refused(db, changes):
    db.add(audit_row(**changes))
    with pytest.raises(IntegrityError):
        db.flush()


def test_waiting_for_the_otp_can_be_logged(db):
    db.add(audit_row(tier=1, outcome=None, next_step="ask_otp"))
    db.flush()


def test_ledger_keeps_whole_rupees_and_refuses_impossible_fees(db):
    customer = Customer(label="placeholder", is_placeholder=True)
    db.add(customer)
    db.flush()
    card = Card(customer_id=customer.id, credit_limit=50_000, issued_on=date(2026, 1, 1))
    db.add(card)
    db.flush()
    fee = Fee(card_id=card.id, kind="late", amount=500, charged_on=date(2026, 6, 1))
    db.add(fee)
    db.flush()
    db.refresh(fee)
    assert type(fee.amount) is int and fee.amount == 500
    db.add(Fee(card_id=card.id, kind="late", amount=0, charged_on=date(2026, 6, 1)))
    with pytest.raises(IntegrityError):
        db.flush()


def test_money_columns_are_not_floats(db):
    query = text(
        "SELECT data_type FROM information_schema.columns WHERE (table_name, column_name) "
        "IN (('fees', 'amount'), ('cards', 'credit_limit'))"
    )
    assert db.execute(query).scalars().all() == ["integer", "integer"]
