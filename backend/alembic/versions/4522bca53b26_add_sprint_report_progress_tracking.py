
"""add sprint report progress tracking

Revision ID: 4522bca53b26
Revises: e57729d0c91e
Create Date: 2027-01-01 09:53:26.071641

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision: str = "4522bca53b26"
down_revision: Union[str, Sequence[str], None] = "e57729d0c91e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add progress tracking to sprint reports."""

    op.add_column(
        "sprint_reports",
        sa.Column(
            "progress_pct",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )

    # Backfill existing reports according to their status.
    op.execute(
        """
        UPDATE sprint_reports
        SET progress_pct = CASE
            WHEN status = 'COMPLETED' THEN 100
            WHEN status = 'PROCESSING' THEN 10
            ELSE 0
        END
        """
    )

    # Prevent invalid progress percentages.
    op.create_check_constraint(
        "ck_sprint_reports_progress_pct",
        "sprint_reports",
        "progress_pct >= 0 AND progress_pct <= 100",
    )


def downgrade() -> None:
    """Remove progress tracking from sprint reports."""

    op.drop_constraint(
        "ck_sprint_reports_progress_pct",
        "sprint_reports",
        type_="check",
    )

    op.drop_column(
        "sprint_reports",
        "progress_pct",
    )
