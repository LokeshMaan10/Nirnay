"""demo sessions, cards, fees, service_requests, audit_log

The audit log is append-only: the database itself refuses to change or delete a row.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

WAITING = "'intent', 'fee', 'card_reason', 'limit', 'confirm', 'otp'"


def _id() -> sa.Column:
    return sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True)


def _session(**options) -> sa.Column:
    return sa.Column("session_id", sa.Uuid(), sa.ForeignKey("demo_sessions.id"), **options)


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    # Which invented profile this customer is. Empty for the old placeholder customers.
    op.add_column("customers", sa.Column("profile", sa.Text()))
    op.create_unique_constraint("uq_customers_profile", "customers", ["profile"])
    # Sent by the page, so that sending the same message again does not save it twice.
    op.add_column("messages", sa.Column("client_id", sa.Uuid()))
    op.create_unique_constraint(
        "uq_messages_client_id", "messages", ["conversation_id", "client_id"]
    )

    op.create_table(
        "demo_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey("conversations.id"), nullable=False),
        _created_at(),
        sa.UniqueConstraint("conversation_id", name="uq_demo_sessions_conversation_id"),
    )
    op.create_index("ix_demo_sessions_created_at", "demo_sessions", ["created_at"])
    op.create_table(
        "cards",
        _id(),
        _session(nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("credit_limit", sa.Integer(), nullable=False),  # whole rupees
        sa.Column("address_changed_on", sa.Date()),
        sa.Column(
            "replaced_on",
            postgresql.ARRAY(sa.Date()),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        _created_at(),
        sa.UniqueConstraint("session_id", name="uq_cards_session_id"),  # one card each
        sa.CheckConstraint(
            "status IN ('active', 'frozen', 'fraud_review')", name="ck_cards_status"
        ),
        sa.CheckConstraint("credit_limit >= 0", name="ck_cards_credit_limit"),
    )
    op.create_table(
        "fees",
        _id(),
        sa.Column("card_id", sa.BigInteger(), sa.ForeignKey("cards.id"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),  # whole rupees
        sa.Column("charged_on", sa.Date(), nullable=False),
        sa.Column("refunded_on", sa.Date()),
        _created_at(),
        sa.CheckConstraint("amount > 0", name="ck_fees_amount"),
        sa.CheckConstraint("refunded_on >= charged_on", name="ck_fees_refunded_on"),
    )
    op.create_index("ix_fees_card_id", "fees", ["card_id"])
    op.create_table(
        "service_requests",
        _id(),
        _session(nullable=False),
        sa.Column("intent", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Double(), nullable=False),
        # What was asked for: fee, reason or limit, and the customer's own words.
        sa.Column("fields", postgresql.JSONB(), nullable=False),
        # What the request waits for now. Empty when it is finished.
        sa.Column("waiting_for", sa.Text()),
        # What Nirnay has asked already. Each thing is asked at most once.
        sa.Column("asked", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("trust_tier", sa.SmallInteger(), nullable=False),
        sa.Column("trust_reason", sa.Text()),
        sa.Column("tier", sa.SmallInteger()),
        sa.Column("outcome", sa.Text()),
        sa.Column("reason", sa.Text()),
        sa.Column("risk", postgresql.JSONB()),  # band and reasons, only for limit increases
        sa.Column("otp_hash", sa.Text()),
        sa.Column("otp_expires_at", sa.DateTime(timezone=True)),
        sa.Column("otp_tries", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("review_note", sa.Text()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        _created_at(),
        sa.CheckConstraint(
            "intent IN ('fee_refund', 'card_replacement', 'limit_increase', 'other')",
            name="ck_service_requests_intent",
        ),
        sa.CheckConstraint(
            f"waiting_for IN ({WAITING}, 'human')", name="ck_service_requests_waiting_for"
        ),
        sa.CheckConstraint("tier BETWEEN 0 AND 3", name="ck_service_requests_tier"),
        sa.CheckConstraint("trust_tier BETWEEN 0 AND 3", name="ck_service_requests_trust_tier"),
        sa.CheckConstraint(
            "outcome IN ('approved', 'declined', 'needs_info', 'escalated', 'cancelled', 'closed')",
            name="ck_service_requests_outcome",
        ),
    )
    op.create_index("ix_service_requests_session_id", "service_requests", ["session_id"])
    # The customer can only be asked about one request at a time.
    op.create_index(
        "uq_service_requests_one_open",
        "service_requests",
        ["session_id"],
        unique=True,
        postgresql_where=sa.text(f"waiting_for IN ({WAITING})"),
    )
    op.create_table(
        "audit_log",
        _id(),
        # Both may be empty: something that fails early must be logged too.
        _session(),
        sa.Column("request_id", sa.BigInteger(), sa.ForeignKey("service_requests.id")),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("input", postgresql.JSONB(), nullable=False),
        sa.Column("model_versions", postgresql.JSONB(), nullable=False),
        sa.Column("policy_version", sa.Text(), nullable=False),
        sa.Column("trust_tier", sa.SmallInteger()),
        sa.Column("trust_reason", sa.Text()),
        sa.Column("tier", sa.SmallInteger(), nullable=False),
        sa.Column("outcome", sa.Text()),  # empty while waiting for a yes or the OTP
        sa.Column("next_step", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "actor IN ('system', 'customer', 'reviewer')", name="ck_audit_log_actor"
        ),
        sa.CheckConstraint("tier BETWEEN 0 AND 3", name="ck_audit_log_tier"),
        sa.CheckConstraint(
            "outcome IN ('approved', 'declined', 'needs_info', 'escalated', 'cancelled', "
            "'closed', 'failed')",
            name="ck_audit_log_outcome",
        ),
        sa.CheckConstraint(
            "next_step IN ('act', 'confirm', 'ask_otp', 'ask_customer', 'human', 'none')",
            name="ck_audit_log_next_step",
        ),
        sa.CheckConstraint(
            "outcome IS NOT NULL OR next_step IN ('confirm', 'ask_otp')",
            name="ck_audit_log_open_only_while_waiting",
        ),
    )
    op.create_index("ix_audit_log_request_id", "audit_log", ["request_id"])
    op.create_index("ix_audit_log_session_id", "audit_log", ["session_id"])
    op.execute(
        """
        CREATE FUNCTION audit_log_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only';
        END
        $$
        """
    )
    # Per statement, so it also stops TRUNCATE and a change that matches no rows.
    op.execute(
        """
        CREATE TRIGGER audit_log_no_changes
        BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log
        FOR EACH STATEMENT EXECUTE FUNCTION audit_log_is_append_only()
        """
    )


def downgrade() -> None:
    op.drop_table("audit_log")  # drops its trigger too
    op.execute("DROP FUNCTION audit_log_is_append_only()")
    op.drop_table("service_requests")
    op.drop_table("fees")
    op.drop_table("cards")
    op.drop_table("demo_sessions")
    op.drop_constraint("uq_messages_client_id", "messages")
    op.drop_column("messages", "client_id")
    op.drop_constraint("uq_customers_profile", "customers")
    op.drop_column("customers", "profile")
