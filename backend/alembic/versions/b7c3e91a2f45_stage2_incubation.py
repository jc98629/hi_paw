"""stage2 incubation

Revision ID: b7c3e91a2f45
Revises: d5a0a22ef047
Create Date: 2026-08-20 20:30:00.000000

Stage 2 changes (docs/04-阶段2技术开发文档 §六):
- events.day_index backfilled to 1 for existing stage-1 rows, plus the
  (pair_id, day_index) unique constraint;
- pets hatch/appearance/name columns;
- new pet_traits table with source event reference;
- optional users.gender for avatar display.

SQLite has no ALTER CONSTRAINT support, so table changes go through Alembic
batch mode (copy-and-move).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7c3e91a2f45"
down_revision: str | None = "d5a0a22ef047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.add_column(
            sa.Column("day_index", sa.Integer(), nullable=False, server_default="1")
        )
        batch.create_unique_constraint("uq_event_pair_day", ["pair_id", "day_index"])

    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("gender", sa.String(length=8), nullable=True))

    with op.batch_alter_table("pets") as batch:
        batch.add_column(sa.Column("hatched_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("hatch_rules_version", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("appearance", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("name", sa.String(length=12), nullable=True))
        batch.add_column(sa.Column("name_proposal", sa.String(length=12), nullable=True))
        batch.add_column(sa.Column("name_proposed_by", sa.String(length=36), nullable=True))
        batch.add_column(
            sa.Column("name_status", sa.String(length=16), nullable=False, server_default="none")
        )
        batch.create_foreign_key(
            "fk_pets_name_proposed_by_users",
            "users",
            ["name_proposed_by"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "pet_traits",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("pet_id", sa.String(length=36), nullable=False),
        sa.Column("trait", sa.String(length=16), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("source_event_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["pet_id"], ["pets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_event_id"], ["events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pet_id", "trait", name="uq_pet_trait"),
    )
    op.create_index(op.f("ix_pet_traits_pet_id"), "pet_traits", ["pet_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_pet_traits_pet_id"), table_name="pet_traits")
    op.drop_table("pet_traits")
    with op.batch_alter_table("pets") as batch:
        batch.drop_constraint("fk_pets_name_proposed_by_users", type_="foreignkey")
        batch.drop_column("name_status")
        batch.drop_column("name_proposed_by")
        batch.drop_column("name_proposal")
        batch.drop_column("name")
        batch.drop_column("appearance")
        batch.drop_column("hatch_rules_version")
        batch.drop_column("hatched_at")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("gender")
    with op.batch_alter_table("events") as batch:
        batch.drop_constraint("uq_event_pair_day", type_="unique")
        batch.drop_column("day_index")
