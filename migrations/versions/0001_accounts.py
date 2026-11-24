"""Initial account, quota and sandbox subscription tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001_accounts"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("stripe_customer", sa.String(255), unique=True),
        sa.Column("checkout_session", sa.String(255)),
        sa.Column("premium_until", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("preview_until", sa.BigInteger, nullable=False, server_default="0"),
    )
    op.create_table(
        "usage_windows",
        sa.Column("scope", sa.String(80), primary_key=True),
        sa.Column("ends", sa.BigInteger, nullable=False),
        sa.Column("count", sa.Integer, nullable=False),
    )
    op.create_table(
        "billing_events",
        sa.Column("id", sa.String(255), primary_key=True),
        sa.Column("processed_at", sa.BigInteger, nullable=False),
    )
