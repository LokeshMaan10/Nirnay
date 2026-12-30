"""extra answers for the reviewer, and a person who can take over a chat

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
    op.add_column("demo_sessions", sa.Column("person_at", sa.DateTime(timezone=True)))
    op.drop_constraint("ck_messages_role", "messages")
    op.create_check_constraint(
        "ck_messages_role", "messages", "role IN ('customer', 'assistant', 'person')"
    )


def downgrade() -> None:
    # The older version only knows two roles. What a person wrote stays, with its sender in the
    # text. The extra answers stay in the chat and in the audit log.
    op.execute(
        "UPDATE messages SET role = 'assistant', text = 'Person from our team: ' || text "
        "WHERE role = 'person'"
    )
    op.drop_constraint("ck_messages_role", "messages")
    op.create_check_constraint("ck_messages_role", "messages", "role IN ('customer', 'assistant')")
    op.drop_column("demo_sessions", "person_at")
    op.drop_column("service_requests", "extra")
