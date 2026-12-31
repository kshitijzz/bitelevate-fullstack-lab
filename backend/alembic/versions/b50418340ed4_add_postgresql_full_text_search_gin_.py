"""add PostgreSQL full text search GIN index

Revision ID: b50418340ed4
Revises: 1bb6414e3a7e
Create Date: 2026-12-22 12:28:01.014204

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision: str = "b50418340ed4"
down_revision: Union[str, Sequence[str], None] = "1bb6414e3a7e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create PostgreSQL full-text search GIN index."""

    # Preserve compatibility with SQLite.
    if op.get_context().dialect.name != "postgresql":
        return

    op.execute(
        sa.text("""
            CREATE INDEX ix_tasks_fulltext_search
            ON tasks
            USING GIN (
                to_tsvector(
                    'english',
                    title || ' ' || coalesce(description, '')
                )
            )
        """)
    )


def downgrade() -> None:
    """Remove PostgreSQL full-text search GIN index."""

    if op.get_context().dialect.name != "postgresql":
        return

    op.execute(
        sa.text("""
            DROP INDEX IF EXISTS ix_tasks_fulltext_search
        """)
    )