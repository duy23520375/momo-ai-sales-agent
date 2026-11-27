"""Add password_hash to customers for account login."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_customer_password"
down_revision: str | None = "0001_init"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("customers", sa.Column("password_hash", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("customers", "password_hash")
