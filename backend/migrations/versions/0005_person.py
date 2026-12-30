"""extra answers for the reviewer

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-30
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("service_requests", sa.Column("extra", JSONB, nullable=True))


def downgrade() -> None:
    # The answers stay in the chat and in the audit log.
    op.drop_column("service_requests", "extra")
