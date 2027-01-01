"""add optimistic locking version to tasks

Revision ID: 4b465fb81b5b
Revises: f23d1570cc8c
Create Date: 2026-12-18 10:59:08.027721

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4b465fb81b5b'
down_revision: Union[str, Sequence[str], None] = 'f23d1570cc8c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add version column for optimistic locking."""
    op.add_column(
        'tasks',
        sa.Column(
            'version',
            sa.Integer(),
            server_default='1',
            nullable=False
        )
    )


def downgrade() -> None:
    """Remove optimistic locking version column."""
    op.drop_column('tasks', 'version')