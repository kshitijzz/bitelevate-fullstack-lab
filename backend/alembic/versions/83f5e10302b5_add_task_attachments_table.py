"""add task attachments table

Revision ID: 83f5e10302b5
Revises: b50418340ed4
Create Date: 2026-12-23 12:15:45.307805

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision: str = "83f5e10302b5"
down_revision: Union[str, Sequence[str], None] = "b50418340ed4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create task attachments table."""

    op.create_table(
        "task_attachments",

        sa.Column(
            "id",
            sa.String(),
            nullable=False,
        ),

        sa.Column(
            "task_id",
            sa.String(),
            nullable=False,
        ),

        sa.Column(
            "uploaded_by",
            sa.String(),
            nullable=True,
        ),

        sa.Column(
            "filename",
            sa.String(255),
            nullable=False,
        ),

        sa.Column(
            "object_key",
            sa.String(512),
            nullable=False,
        ),

        sa.Column(
            "content_type",
            sa.String(100),
            nullable=False,
        ),

        sa.Column(
            "size_bytes",
            sa.Integer(),
            nullable=False,
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
            ondelete="CASCADE",
        ),

        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),

        sa.PrimaryKeyConstraint("id"),

        sa.UniqueConstraint("object_key"),
    )

    op.create_index(
        "ix_task_attachments_task_id",
        "task_attachments",
        ["task_id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove task attachments table."""

    op.drop_index(
        "ix_task_attachments_task_id",
        table_name="task_attachments",
    )

    op.drop_table("task_attachments")