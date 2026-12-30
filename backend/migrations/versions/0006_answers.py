"""answers from documents: their sources, saved answers, and documents that are not in git

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-30
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _time(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.add_column("messages", sa.Column("info", JSONB, nullable=True))
    op.create_table(
        "saved_answers",
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("model", sa.Text, nullable=False),
        _time("created_at"),
    )
    op.create_table(
        "documents",
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("content", sa.Text, nullable=False),
        _time("loaded_at"),
    )


def downgrade() -> None:
    op.drop_table("documents")  # comes back with scripts/load_documents.py
    op.drop_table("saved_answers")
    op.drop_column("messages", "info")
