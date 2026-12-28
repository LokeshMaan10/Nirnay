"""cards, fees, service_requests, audit_log

Draft for Phase 5. The audit log is append-only: the database itself refuses to change
or delete a row.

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


def _id() -> sa.Column:
    return sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True)


def _customer() -> sa.Column:
    return sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False)


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    op.create_table(
        "cards",
        _id(),
        _customer(),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'active'")),
        sa.Column("credit_limit", sa.Integer(), nullable=False),  # whole rupees
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("replaced_on", sa.Date()),
        _created_at(),
        sa.CheckConstraint(
            "status IN ('active', 'frozen', 'fraud_review', 'replaced')", name="ck_cards_status"
        ),
        sa.CheckConstraint("credit_limit >= 0", name="ck_cards_credit_limit"),
        sa.CheckConstraint("replaced_on >= issued_on", name="ck_cards_replaced_on"),
    )
    op.create_index("ix_cards_customer_id", "cards", ["customer_id"])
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
        _customer(),
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey("conversations.id")),
        sa.Column("intent", sa.Text(), nullable=False),
        # What was asked for: fee, reason or limit. Different for each intent.
        sa.Column("fields", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("tier", sa.SmallInteger()),
        sa.Column("outcome", sa.Text()),  # empty while the request is still open
        _created_at(),
        sa.CheckConstraint(
            "intent IN ('fee_refund', 'card_replacement', 'limit_increase', 'other')",
            name="ck_service_requests_intent",
        ),
        sa.CheckConstraint("tier BETWEEN 0 AND 3", name="ck_service_requests_tier"),
        sa.CheckConstraint(
            "outcome IN ('approved', 'declined', 'needs_info', 'escalated')",
            name="ck_service_requests_outcome",
        ),
    )
    op.create_index("ix_service_requests_customer_id", "service_requests", ["customer_id"])
    op.create_table(
        "audit_log",
        _id(),
        # May be empty: a request that fails early must be logged too.
        sa.Column("request_id", sa.BigInteger(), sa.ForeignKey("service_requests.id")),
        sa.Column("input", postgresql.JSONB(), nullable=False),
        sa.Column("model_versions", postgresql.JSONB(), nullable=False),
        sa.Column("policy_version", sa.Text(), nullable=False),
        sa.Column("tier", sa.SmallInteger(), nullable=False),
        sa.Column("outcome", sa.Text()),  # empty while waiting for the OTP
        sa.Column("next_step", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        _created_at(),
        sa.CheckConstraint("tier BETWEEN 0 AND 3", name="ck_audit_log_tier"),
        sa.CheckConstraint(
            "outcome IN ('approved', 'declined', 'needs_info', 'escalated')",
            name="ck_audit_log_outcome",
        ),
        sa.CheckConstraint(
            "next_step IN ('act', 'ask_otp', 'ask_customer', 'human')",
            name="ck_audit_log_next_step",
        ),
        sa.CheckConstraint(
            "outcome IS NOT NULL OR next_step = 'ask_otp'", name="ck_audit_log_open_only_for_otp"
        ),
    )
    op.create_index("ix_audit_log_request_id", "audit_log", ["request_id"])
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
