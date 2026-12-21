"""add task labels due date and filter indexes

Revision ID: 1bb6414e3a7e
Revises: 4b465fb81b5b
Create Date: 2026-12-21 11:15:40.139930

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision: str = "1bb6414e3a7e"
down_revision: Union[str, Sequence[str], None] = "4b465fb81b5b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add task filtering fields and indexes."""

    # Existing tasks receive an empty labels array.
    op.add_column(
        "tasks",
        sa.Column(
            "labels",
            sa.JSON(),
            server_default="[]",
            nullable=False,
        ),
    )

    # Existing tasks have no deadline by default.
    op.add_column(
        "tasks",
        sa.Column(
            "due_date",
            sa.Date(),
            nullable=True,
        ),
    )

    # Optimize filtering by assignee.
    op.create_index(
        "ix_tasks_project_assignee_id",
        "tasks",
        ["project_id", "assignee_id", "id"],
        unique=False,
    )

    # Optimize filtering by due date.
    op.create_index(
        "ix_tasks_project_due_date",
        "tasks",
        ["project_id", "due_date"],
        unique=False,
    )

    # Optimize filtering by priority.
    op.create_index(
        "ix_tasks_project_priority_id",
        "tasks",
        ["project_id", "priority", "id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove task filtering fields and indexes."""

    op.drop_index(
        "ix_tasks_project_priority_id",
        table_name="tasks",
    )

    op.drop_index(
        "ix_tasks_project_due_date",
        table_name="tasks",
    )

    op.drop_index(
        "ix_tasks_project_assignee_id",
        table_name="tasks",
    )

    op.drop_column("tasks", "due_date")
    op.drop_column("tasks", "labels")