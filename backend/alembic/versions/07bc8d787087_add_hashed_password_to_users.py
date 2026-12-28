"""add hashed password to users

Revision ID: 07bc8d787087
Revises: c82f6e930d41
Create Date: 2026-12-07 12:26:06.820106

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "07bc8d787087"
down_revision: Union[str, Sequence[str], None] = "c82f6e930d41"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add hashed password column to users table."""
    op.add_column(
        "users",
        sa.Column(
            "hashed_password",
            sa.String(length=255),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Remove hashed password column from users table."""
    op.drop_column("users", "hashed_password")