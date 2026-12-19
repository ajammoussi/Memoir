"""chat message seq

Revision ID: bc62759d5993
Revises: 1ccef1148b3c
Create Date: 2026-11-28

Adds a monotonic sequence primary key so message order is stable even when
several rows share the same transaction timestamp.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "bc62759d5993"
down_revision: str | None = "1ccef1148b3c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("chat_messages_session_idx", table_name="chat_messages")
    op.add_column("chat_messages", sa.Column("seq", sa.BigInteger(), autoincrement=True, nullable=True))
    op.execute("CREATE SEQUENCE IF NOT EXISTS chat_messages_seq_seq")
    op.execute("ALTER TABLE chat_messages ALTER COLUMN seq SET DEFAULT nextval('chat_messages_seq_seq')")
    op.execute("UPDATE chat_messages SET seq = nextval('chat_messages_seq_seq') WHERE seq IS NULL")
    op.execute("ALTER TABLE chat_messages ALTER COLUMN seq SET NOT NULL")
    op.drop_constraint("chat_messages_pkey", "chat_messages", type_="primary")
    op.create_primary_key("chat_messages_pkey", "chat_messages", ["seq"])
    op.create_unique_constraint("chat_messages_id_uniq", "chat_messages", ["id"])
    op.create_index("chat_messages_session_idx", "chat_messages", ["session_id", "seq"])


def downgrade() -> None:
    op.drop_index("chat_messages_session_idx", table_name="chat_messages")
    op.drop_constraint("chat_messages_id_uniq", "chat_messages", type_="unique")
    op.drop_constraint("chat_messages_pkey", "chat_messages", type_="primary")
    op.drop_column("chat_messages", "seq")
    op.create_primary_key("chat_messages_pkey", "chat_messages", ["id"])
    op.create_index("chat_messages_session_idx", "chat_messages", ["session_id", "created_at"])
