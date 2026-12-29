"""create audit logs table

Revision ID: f23d1570cc8c
Revises: 55132ffb2af1
Create Date: 2026-12-11 12:03:09.373037
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision: str = "f23d1570cc8c"
down_revision: Union[str, Sequence[str], None] = "55132ffb2af1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create audit logs table."""

    op.create_table(
        "audit_logs",

        sa.Column(
            "id",
            sa.String(),
            nullable=False,
        ),

        sa.Column(
            "action",
            sa.String(length=50),
            nullable=False,
        ),

        sa.Column(
            "entity_type",
            sa.String(length=50),
            nullable=False,
        ),

        sa.Column(
            "entity_id",
            sa.String(),
            nullable=False,
        ),

        sa.Column(
            "entity_name",
            sa.String(length=255),
            nullable=False,
        ),

        sa.Column(
            "project_id",
            sa.String(),
            nullable=False,
        ),

        sa.Column(
            "actor_id",
            sa.String(),
            nullable=True,
        ),

        sa.Column(
            "actor_name",
            sa.String(length=255),
            nullable=False,
        ),

        sa.Column(
            "old_value",
            sa.JSON(),
            nullable=True,
        ),

        sa.Column(
            "new_value",
            sa.JSON(),
            nullable=True,
        ),

        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),

        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            ondelete="CASCADE",
        ),

        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_audit_logs_project_timestamp",
        "audit_logs",
        ["project_id", "timestamp"],
        unique=False,
    )


def downgrade() -> None:
    """Remove audit logs table."""

    op.drop_index(
        "ix_audit_logs_project_timestamp",
        table_name="audit_logs",
    )

    op.drop_table("audit_logs")