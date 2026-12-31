
"""add sprint reports table

Revision ID: e57729d0c91e
Revises: 83f5e10302b5
Create Date: 2026-12-31 10:39:17.169448

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision: str = "e57729d0c91e"

down_revision: Union[str, Sequence[str], None] = (
    "83f5e10302b5"
)

branch_labels: Union[str, Sequence[str], None] = None

depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the sprint reports table and indexes."""

    op.create_table(
        "sprint_reports",

        sa.Column(
            "id",
            sa.String(),
            nullable=False,
        ),

        sa.Column(
            "project_id",
            sa.String(),
            nullable=False,
        ),

        sa.Column(
            "requested_by",
            sa.String(),
            nullable=True,
        ),

        sa.Column(
            "format",
            sa.Enum(
                "CSV",
                "PDF",
                name="sprint_report_format",
            ),
            nullable=False,
        ),

        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "PROCESSING",
                "COMPLETED",
                "FAILED",
                name="sprint_report_status",
            ),
            nullable=False,
        ),

        sa.Column(
            "filename",
            sa.String(length=255),
            nullable=True,
        ),

        sa.Column(
            "object_key",
            sa.String(length=512),
            nullable=True,
        ),

        sa.Column(
            "size_bytes",
            sa.Integer(),
            nullable=True,
        ),

        sa.Column(
            "download_token_hash",
            sa.String(length=64),
            nullable=True,
        ),

        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),

        sa.Column(
            "error_message",
            sa.Text(),
            nullable=True,
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),

        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),

        # Foreign key constraints.

        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            ondelete="CASCADE",
        ),

        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),

        # Primary key.

        sa.PrimaryKeyConstraint("id"),

        # Unique constraints.

        sa.UniqueConstraint("download_token_hash"),

        sa.UniqueConstraint("object_key"),
    )

    # Efficient project report history queries.

    op.create_index(
        "ix_sprint_reports_project_created_at",
        "sprint_reports",
        ["project_id", "created_at"],
        unique=False,
    )

    # Efficient requester-based queries.

    op.create_index(
        "ix_sprint_reports_requested_by",
        "sprint_reports",
        ["requested_by"],
        unique=False,
    )

    # Efficient report status queries.

    op.create_index(
        "ix_sprint_reports_status",
        "sprint_reports",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    """Remove the sprint reports table and enum types."""

    op.drop_index(
        "ix_sprint_reports_status",
        table_name="sprint_reports",
    )

    op.drop_index(
        "ix_sprint_reports_requested_by",
        table_name="sprint_reports",
    )

    op.drop_index(
        "ix_sprint_reports_project_created_at",
        table_name="sprint_reports",
    )

    # Drop the table before removing its enum types.

    op.drop_table("sprint_reports")

    # PostgreSQL enum types are independent schema objects.
    # Explicit cleanup allows the migration to be reapplied.

    bind = op.get_bind()

    if bind.dialect.name == "postgresql":

        sa.Enum(
            "PENDING",
            "PROCESSING",
            "COMPLETED",
            "FAILED",
            name="sprint_report_status",
        ).drop(
            bind,
            checkfirst=True,
        )

        sa.Enum(
            "CSV",
            "PDF",
            name="sprint_report_format",
        ).drop(
            bind,
            checkfirst=True,
        )
