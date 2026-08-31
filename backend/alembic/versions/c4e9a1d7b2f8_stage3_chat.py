"""stage3 chat

Revision ID: c4e9a1d7b2f8
Revises: b7c3e91a2f45
Create Date: 2026-08-20 22:30:00.000000

Stage 3 changes (docs/05-阶段3技术开发文档 §六):
- chat_messages table for the shared conversation (user/pet/safety senders);
- pets mute/conversation/personality columns;
- model_call_logs (no chat content, no prompts, no keys — 交接文档第 13 节);
- personality_compilations audit trail for initial/evolve candidates.

SQLite has no ALTER CONSTRAINT support, so table changes go through Alembic
batch mode (copy-and-move).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c4e9a1d7b2f8"
down_revision: str | None = "b7c3e91a2f45"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("pair_id", sa.String(length=36), nullable=False),
        sa.Column("sender_type", sa.String(length=8), nullable=False),
        sa.Column("sender_user_id", sa.String(length=36), nullable=True),
        sa.Column("content", sa.String(length=1000), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["pair_id"], ["pairs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_chat_message_idempotency_key"),
    )
    op.create_index(op.f("ix_chat_messages_pair_id"), "chat_messages", ["pair_id"], unique=False)
    op.create_index(
        op.f("ix_chat_messages_sender_user_id"),
        "chat_messages",
        ["sender_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_chat_messages_created_at"),
        "chat_messages",
        ["created_at"],
        unique=False,
    )

    with op.batch_alter_table("pets") as batch:
        batch.add_column(sa.Column("is_muted", sa.Boolean(), nullable=False, server_default="0"))
        batch.add_column(
            sa.Column("pet_conversation_active", sa.Boolean(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column(
                "pet_conversation_last_active_at", sa.DateTime(timezone=True), nullable=True
            )
        )
        batch.add_column(sa.Column("personality_profile", sa.JSON(), nullable=True))
        batch.add_column(
            sa.Column("personality_updated_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.add_column(sa.Column("profile_version", sa.Integer(), nullable=True))

    op.create_table(
        "model_call_logs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("pair_id", sa.String(length=36), nullable=False),
        sa.Column("module", sa.String(length=16), nullable=False),
        sa.Column("model_name", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column("first_parse_ok", sa.Boolean(), nullable=False),
        sa.Column("outcome", sa.String(length=48), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("degraded", sa.Boolean(), nullable=False),
        sa.Column("fail_reason", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["pair_id"], ["pairs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_model_call_logs_pair_id"),
        "model_call_logs",
        ["pair_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_model_call_logs_created_at"), "model_call_logs", ["created_at"], unique=False
    )

    op.create_table(
        "personality_compilations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("pet_id", sa.String(length=36), nullable=False),
        sa.Column("mode", sa.String(length=8), nullable=False),
        sa.Column("profile", sa.JSON(), nullable=False),
        sa.Column("profile_version", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("fail_reason", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["pet_id"], ["pets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_personality_compilations_pet_id"),
        "personality_compilations",
        ["pet_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_personality_compilations_pet_id"), table_name="personality_compilations"
    )
    op.drop_table("personality_compilations")
    op.drop_index(op.f("ix_model_call_logs_created_at"), table_name="model_call_logs")
    op.drop_index(op.f("ix_model_call_logs_pair_id"), table_name="model_call_logs")
    op.drop_table("model_call_logs")
    with op.batch_alter_table("pets") as batch:
        batch.drop_column("profile_version")
        batch.drop_column("personality_updated_at")
        batch.drop_column("personality_profile")
        batch.drop_column("pet_conversation_last_active_at")
        batch.drop_column("pet_conversation_active")
        batch.drop_column("is_muted")
    op.drop_index(op.f("ix_chat_messages_created_at"), table_name="chat_messages")
    op.drop_index(op.f("ix_chat_messages_sender_user_id"), table_name="chat_messages")
    op.drop_index(op.f("ix_chat_messages_pair_id"), table_name="chat_messages")
    op.drop_table("chat_messages")
