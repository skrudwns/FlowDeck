"""add baseline chains to brief claims

Revision ID: 7c3d9e1f2a50
Revises: 5b7e2c9d1a40
Create Date: 2026-12-11 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c3d9e1f2a50"
down_revision: str | Sequence[str] | None = "5b7e2c9d1a40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("brief_claims", sa.Column("baseline_chains", sa.Text(), nullable=True))
    op.add_column("brief_claims", sa.Column("baseline_hit", sa.Boolean(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("brief_claims", "baseline_hit")
    op.drop_column("brief_claims", "baseline_chains")
