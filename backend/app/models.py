"""Database tables."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    # Which invented profile this is. Empty for the old placeholder customers.
    profile: Mapped[str | None] = mapped_column(Text, unique=True)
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
        CheckConstraint("role IN ('customer', 'assistant', 'person')", name="ck_messages_role"),
        UniqueConstraint("conversation_id", "client_id", name="uq_messages_client_id"),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # Sent by the page, so that sending the same message again does not save it twice.
    client_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Only for an answer from the documents: its passages, and if the language model wrote it.
    info: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DemoSession(Base):
    """One visitor's private copy of a customer. The id can't be guessed."""

    __tablename__ = "demo_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=text("gen_random_uuid()")
    )
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"), unique=True)
    # The choices of a visitor who built a customer. Empty for the eight demo customers.
    custom: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    # A person has taken over the chat: when, or when they last wrote. Empty: Nirnay answers.
    person_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'frozen', 'fraud_review')", name="ck_cards_status"),
        CheckConstraint("credit_limit >= 0", name="ck_cards_credit_limit"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("demo_sessions.id"), unique=True)
    status: Mapped[str] = mapped_column(Text)
    credit_limit: Mapped[int] = mapped_column(Integer)  # whole rupees
    address_changed_on: Mapped[date | None] = mapped_column(Date)
    replaced_on: Mapped[list[date]] = mapped_column(ARRAY(Date), server_default=text("'{}'"))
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


WAITING = "'guess', 'intent', 'fee', 'card_reason', 'limit', 'confirm', 'otp'"


class ServiceRequest(Base):
    __tablename__ = "service_requests"
    __table_args__ = (
        CheckConstraint(
            "intent IN ('fee_refund', 'card_replacement', 'limit_increase', 'other')",
            name="ck_service_requests_intent",
        ),
        CheckConstraint(
            f"waiting_for IN ({WAITING}, 'human')", name="ck_service_requests_waiting_for"
        ),
        CheckConstraint("tier BETWEEN 0 AND 3", name="ck_service_requests_tier"),
        CheckConstraint("trust_tier BETWEEN 0 AND 3", name="ck_service_requests_trust_tier"),
        CheckConstraint(
            "outcome IN ('approved', 'declined', 'needs_info', 'escalated', 'cancelled', 'closed')",
            name="ck_service_requests_outcome",
        ),
        # The customer can only be asked about one request at a time.
        Index(
            "uq_service_requests_one_open",
            "session_id",
            unique=True,
            postgresql_where=text(f"waiting_for IN ({WAITING})"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("demo_sessions.id"), index=True)
    intent: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Double)
    fields: Mapped[dict] = mapped_column(JSONB)  # fee_id, card_reason, requested_limit, texts
    waiting_for: Mapped[str | None] = mapped_column(Text)  # empty when finished
    asked: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'"))
    trust_tier: Mapped[int] = mapped_column(SmallInteger)
    trust_reason: Mapped[str | None] = mapped_column(Text)
    tier: Mapped[int | None] = mapped_column(SmallInteger)
    outcome: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    risk: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))  # never the probability
    # What the customer told the person who decides (app/extra.py). No rule or model reads it.
    extra: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    otp_hash: Mapped[str | None] = mapped_column(Text)
    otp_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    otp_tries: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"))
    review_note: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    """One row per step. A trigger in the database refuses updates and deletes."""

    __tablename__ = "audit_log"
    __table_args__ = (
        CheckConstraint("actor IN ('system', 'customer', 'reviewer')", name="ck_audit_log_actor"),
        CheckConstraint("tier BETWEEN 0 AND 3", name="ck_audit_log_tier"),
        CheckConstraint(
            "outcome IN ('approved', 'declined', 'needs_info', 'escalated', 'cancelled', "
            "'closed', 'failed')",
            name="ck_audit_log_outcome",
        ),
        CheckConstraint(
            "next_step IN ('act', 'confirm', 'ask_otp', 'ask_customer', 'human', 'none')",
            name="ck_audit_log_next_step",
        ),
        CheckConstraint(
            "outcome IS NOT NULL OR next_step IN ('confirm', 'ask_otp')",
            name="ck_audit_log_open_only_while_waiting",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("demo_sessions.id"), index=True)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("service_requests.id"), index=True)
    actor: Mapped[str] = mapped_column(Text)
    input: Mapped[dict] = mapped_column(JSONB)
    model_versions: Mapped[dict] = mapped_column(JSONB)
    policy_version: Mapped[str] = mapped_column(Text)
    trust_tier: Mapped[int | None] = mapped_column(SmallInteger)
    trust_reason: Mapped[str | None] = mapped_column(Text)
    tier: Mapped[int] = mapped_column(SmallInteger)
    outcome: Mapped[str | None] = mapped_column(Text)  # empty while waiting for a yes or the OTP
    next_step: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SavedAnswer(Base):
    """An answer of the language model, so that an equal question is not sent again. The key is a
    hash of the question and the passages; the question itself is not kept here."""

    __tablename__ = "saved_answers"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    content: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Document(Base):
    """Passages of a document that is not in git, such as the RBI rules. See load_documents.py."""

    __tablename__ = "documents"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    content: Mapped[str] = mapped_column(Text)  # the file of rag/build.py, as it is
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
