"""add project members and rbac roles

Revision ID: 55132ffb2af1
Revises: 85d2e119072e
Create Date: 2026-12-10 11:28:19.188681
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision: str = "55132ffb2af1"
down_revision: Union[str, Sequence[str], None] = "85d2e119072e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create project membership table for RBAC."""

    op.create_table(
        "project_members",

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
            "user_id",
            sa.String(),
            nullable=False,
        ),

        sa.Column(
            "role",
            sa.String(length=20),
            server_default="MEMBER",
            nullable=False,
        ),

        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=True,
        ),

        sa.CheckConstraint(
            "role IN ('ADMIN', 'PROJECT_MANAGER', 'MEMBER', 'VIEWER')",
            name="ck_project_member_role",
        ),

        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            ondelete="CASCADE",
        ),

        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
        ),

        sa.PrimaryKeyConstraint("id"),

        sa.UniqueConstraint(
            "project_id",
            "user_id",
            name="uq_project_member",
        ),
    )

    op.create_index(
        op.f("ix_project_members_project_id"),
        "project_members",
        ["project_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_project_members_user_id"),
        "project_members",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove project membership table."""

    op.drop_index(
        op.f("ix_project_members_user_id"),
        table_name="project_members",
    )

    op.drop_index(
        op.f("ix_project_members_project_id"),
        table_name="project_members",
    )

    op.drop_table("project_members")