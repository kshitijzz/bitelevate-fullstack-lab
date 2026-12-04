"""add subtasks checklist table

Revision ID: 8801ea5be7d4
Revises: 09e0297bee45
Create Date: 2026-12-03 09:39:07.367349

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8801ea5be7d4'
down_revision: Union[str, Sequence[str], None] = '09e0297bee45'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        'subtasks',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('is_completed', sa.Boolean(), nullable=False),
        sa.Column('task_id', sa.String(), nullable=False),

        sa.ForeignKeyConstraint(
            ['task_id'],
            ['tasks.id'],
            ondelete='CASCADE'
        ),

        sa.PrimaryKeyConstraint('id')
    )

    op.create_index(
        op.f('ix_subtasks_task_id'),
        'subtasks',
        ['task_id'],
        unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_index(
        op.f('ix_subtasks_task_id'),
        table_name='subtasks'
    )

    op.drop_table('subtasks')