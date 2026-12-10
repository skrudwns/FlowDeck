"""add live monitoring (stated rate, insight changes)

Revision ID: 5b7e2c9d1a40
Revises: 93056eed8186
Create Date: 2026-12-11 17:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5b7e2c9d1a40"
down_revision: str | Sequence[str] | None = "93056eed8186"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("brief_claims", sa.Column("stated_rate", sa.Float(), nullable=True))
    op.add_column("brief_claims", sa.Column("catalog_version", sa.String(length=16), nullable=True))
    op.create_table(
        "insight_changes",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("insight", sa.String(length=40), nullable=False),
        sa.Column("field", sa.String(length=40), nullable=False),
        sa.Column("old", sa.Text(), nullable=True),
        sa.Column("new", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("link", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_insight_changes_insight"), "insight_changes", ["insight"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_insight_changes_insight"), table_name="insight_changes")
    op.drop_table("insight_changes")
    op.drop_column("brief_claims", "catalog_version")
    op.drop_column("brief_claims", "stated_rate")
