"""stage3 review hardening

Revision ID: e6f1b2c3d4a5
Revises: c4e9a1d7b2f8
Create Date: 2026-08-21 18:30:00.000000

Keep the published Stage 3 revision upgradeable in place: this follow-up adds
observability fields, physically isolated safety metadata, and bounded explicit
personality effects for databases already stamped at c4e9a1d7b2f8.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e6f1b2c3d4a5"
down_revision: str | None = "c4e9a1d7b2f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("model_call_logs") as batch:
        batch.add_column(sa.Column("request_id", sa.String(length=36), nullable=True))
        batch.add_column(
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0")
        )
    op.execute(sa.text("UPDATE model_call_logs SET request_id = id WHERE request_id IS NULL"))
    with op.batch_alter_table("model_call_logs") as batch:
        batch.alter_column(
            "request_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
        batch.alter_column(
            "input_tokens",
            existing_type=sa.Integer(),
            server_default=None,
        )
        batch.alter_column(
            "output_tokens",
            existing_type=sa.Integer(),
            server_default=None,
        )
    op.create_index(
        op.f("ix_model_call_logs_request_id"),
        "model_call_logs",
        ["request_id"],
        unique=False,
    )

    op.create_table(
        "safety_model_call_logs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("pair_id", sa.String(length=36), nullable=False),
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column("model_name", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column("first_parse_ok", sa.Boolean(), nullable=False),
        sa.Column("risk_type", sa.String(length=48), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("degraded", sa.Boolean(), nullable=False),
        sa.Column("fail_reason", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["pair_id"], ["pairs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_safety_model_call_logs_pair_id"),
        "safety_model_call_logs",
        ["pair_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_safety_model_call_logs_request_id"),
        "safety_model_call_logs",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_safety_model_call_logs_created_at"),
        "safety_model_call_logs",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "personality_applied_effects",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("pet_id", sa.String(length=36), nullable=False),
        sa.Column("sender_user_id", sa.String(length=36), nullable=False),
        sa.Column("source_message_id", sa.String(length=36), nullable=False),
        sa.Column("trait", sa.String(length=8), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["pet_id"], ["pets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_message_id"], ["chat_messages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "pet_id",
            "source_message_id",
            "trait",
            "direction",
            name="uq_personality_applied_effect_source",
        ),
    )
    op.create_index(
        op.f("ix_personality_applied_effects_pet_id"),
        "personality_applied_effects",
        ["pet_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_personality_applied_effects_sender_user_id"),
        "personality_applied_effects",
        ["sender_user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_personality_applied_effects_sender_user_id"),
        table_name="personality_applied_effects",
    )
    op.drop_index(
        op.f("ix_personality_applied_effects_pet_id"),
        table_name="personality_applied_effects",
    )
    op.drop_table("personality_applied_effects")
    op.drop_index(
        op.f("ix_safety_model_call_logs_created_at"), table_name="safety_model_call_logs"
    )
    op.drop_index(
        op.f("ix_safety_model_call_logs_request_id"), table_name="safety_model_call_logs"
    )
    op.drop_index(
        op.f("ix_safety_model_call_logs_pair_id"), table_name="safety_model_call_logs"
    )
    op.drop_table("safety_model_call_logs")
    op.drop_index(op.f("ix_model_call_logs_request_id"), table_name="model_call_logs")
    with op.batch_alter_table("model_call_logs") as batch:
        batch.drop_column("output_tokens")
        batch.drop_column("input_tokens")
        batch.drop_column("request_id")
