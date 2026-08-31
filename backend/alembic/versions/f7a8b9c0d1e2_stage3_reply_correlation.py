"""stage3 reply correlation

Revision ID: f7a8b9c0d1e2
Revises: e6f1b2c3d4a5
Create Date: 2026-08-22 16:00:00.000000

Link each pet or safety message to the user message that triggered it so an
idempotent replay cannot claim a later, unrelated agent response.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f7a8b9c0d1e2"
down_revision: str | None = "e6f1b2c3d4a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("chat_messages") as batch:
        batch.add_column(
            sa.Column("in_reply_to_message_id", sa.String(length=36), nullable=True)
        )
        batch.create_foreign_key(
            "fk_chat_messages_in_reply_to_message_id_chat_messages",
            "chat_messages",
            ["in_reply_to_message_id"],
            ["id"],
            ondelete="CASCADE",
        )
    # Stage 3 serializes the whole send pipeline per process, so an existing
    # agent row's nearest preceding user row in the same Pair is its trigger.
    # Backfill that relationship before adding the one-reply-per-request index.
    op.execute(
        sa.text(
            """
            UPDATE chat_messages
            SET in_reply_to_message_id = (
                SELECT user_message.id
                FROM chat_messages AS user_message
                WHERE user_message.pair_id = chat_messages.pair_id
                  AND user_message.sender_type = 'user'
                  AND user_message.created_at < chat_messages.created_at
                ORDER BY user_message.created_at DESC
                LIMIT 1
            )
            WHERE sender_type != 'user'
            """
        )
    )
    op.create_index(
        op.f("ix_chat_messages_in_reply_to_message_id"),
        "chat_messages",
        ["in_reply_to_message_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_chat_messages_in_reply_to_message_id"),
        table_name="chat_messages",
    )
    with op.batch_alter_table("chat_messages") as batch:
        batch.drop_constraint(
            "fk_chat_messages_in_reply_to_message_id_chat_messages",
            type_="foreignkey",
        )
        batch.drop_column("in_reply_to_message_id")
