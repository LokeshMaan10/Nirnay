"""a request can wait for the answer to "Do you want a fee refund?"

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

BEFORE = "'intent', 'fee', 'card_reason', 'limit', 'confirm', 'otp'"
AFTER = f"'guess', {BEFORE}"


def _allow(waiting: str) -> None:
    op.drop_index("uq_service_requests_one_open", "service_requests")
    op.drop_constraint("ck_service_requests_waiting_for", "service_requests")
    op.create_check_constraint(
        "ck_service_requests_waiting_for",
        "service_requests",
        f"waiting_for IN ({waiting}, 'human')",
    )
    # The customer can only be asked about one request at a time.
    op.create_index(
        "uq_service_requests_one_open",
        "service_requests",
        ["session_id"],
        unique=True,
        postgresql_where=sa.text(f"waiting_for IN ({waiting})"),
    )


def upgrade() -> None:
    _allow(AFTER)


def downgrade() -> None:
    # The old code doesn't know this question. A person takes over, so nothing gets lost.
    op.execute(
        "UPDATE service_requests SET waiting_for = 'human', outcome = 'escalated' "
        "WHERE waiting_for = 'guess'"
    )
    _allow(BEFORE)
