"""add composite index for task cursor pagination"""

from alembic import op


# Revision identifiers
revision = "a5b4ebbf6bdd"
down_revision = "8801ea5be7d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_tasks_project_id_id",
        "tasks",
        ["project_id", "id"],
        unique=False
    )


def downgrade() -> None:
    op.drop_index(
        "ix_tasks_project_id_id",
        table_name="tasks"
    )