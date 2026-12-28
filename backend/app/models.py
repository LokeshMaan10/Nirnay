"""Database tables."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    is_placeholder: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=text("gen_random_uuid()")
    )
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('customer', 'assistant')", name="ck_messages_role"),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# ---------- Draft for Phase 5: not used by the API yet ----------

OUTCOMES = "outcome IN ('approved', 'declined', 'needs_info', 'escalated')"


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'frozen', 'fraud_review', 'replaced')", name="ck_cards_status"
        ),
        CheckConstraint("credit_limit >= 0", name="ck_cards_credit_limit"),
        CheckConstraint("replaced_on >= issued_on", name="ck_cards_replaced_on"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    credit_limit: Mapped[int] = mapped_column(Integer)  # whole rupees
    issued_on: Mapped[date] = mapped_column(Date)
    replaced_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Fee(Base):
    """The synthetic card ledger."""

    __tablename__ = "fees"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_fees_amount"),
        CheckConstraint("refunded_on >= charged_on", name="ck_fees_refunded_on"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    card_id: Mapped[int] = mapped_column(ForeignKey("cards.id"), index=True)
    kind: Mapped[str] = mapped_column(Text)
    amount: Mapped[int] = mapped_column(Integer)  # whole rupees
    charged_on: Mapped[date] = mapped_column(Date)
    refunded_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ServiceRequest(Base):
    __tablename__ = "service_requests"
    __table_args__ = (
        CheckConstraint(
            "intent IN ('fee_refund', 'card_replacement', 'limit_increase', 'other')",
            name="ck_service_requests_intent",
        ),
        CheckConstraint("tier BETWEEN 0 AND 3", name="ck_service_requests_tier"),
        CheckConstraint(OUTCOMES, name="ck_service_requests_outcome"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id"))
    intent: Mapped[str] = mapped_column(Text)
    fields: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    tier: Mapped[int | None] = mapped_column(SmallInteger)
    outcome: Mapped[str | None] = mapped_column(Text)  # empty while still open
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    """One row per decision. A trigger in the database refuses updates and deletes."""

    __tablename__ = "audit_log"
    __table_args__ = (
        CheckConstraint("tier BETWEEN 0 AND 3", name="ck_audit_log_tier"),
        CheckConstraint(OUTCOMES, name="ck_audit_log_outcome"),
        CheckConstraint(
            "next_step IN ('act', 'ask_otp', 'ask_customer', 'human')",
            name="ck_audit_log_next_step",
        ),
        CheckConstraint(
            "outcome IS NOT NULL OR next_step = 'ask_otp'", name="ck_audit_log_open_only_for_otp"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("service_requests.id"), index=True)
    input: Mapped[dict] = mapped_column(JSONB)
    model_versions: Mapped[dict] = mapped_column(JSONB)
    policy_version: Mapped[str] = mapped_column(Text)
    tier: Mapped[int] = mapped_column(SmallInteger)
    outcome: Mapped[str | None] = mapped_column(Text)  # empty while waiting for the OTP
    next_step: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
