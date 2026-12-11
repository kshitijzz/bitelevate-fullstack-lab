"""Add deleted_at to tasks for soft deletion."""

import sqlalchemy as sa
from alembic import op


revision = "c82f6e930d41"
down_revision = "a5b4ebbf6bdd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tasks", "deleted_at")