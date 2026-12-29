"""a visitor can build a customer; the choices are saved with the session

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-29
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("demo_sessions", sa.Column("custom", JSONB, nullable=True))


def downgrade() -> None:
    # Sessions with a built customer stay, but only their card and fees are known afterwards.
    op.drop_column("demo_sessions", "custom")
