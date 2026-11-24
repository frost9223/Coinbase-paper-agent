"""Add email ownership, session invalidation and a transactional mail queue."""

import sqlalchemy as sa
from alembic import op

revision = "0002_account_mail"
down_revision = "0001_accounts"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("verified_at", sa.BigInteger))
    op.add_column(
        "accounts", sa.Column("session_version", sa.Integer, nullable=False, server_default="0")
    )
    op.create_table(
        "account_mail",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("purpose", sa.String(10), nullable=False),
        sa.Column("session_version", sa.Integer, nullable=False),
        sa.Column("expires_at", sa.BigInteger, nullable=False),
        sa.Column("available_at", sa.BigInteger, nullable=False),
        sa.Column("sent", sa.Boolean, nullable=False),
    )
    op.create_index("ix_account_mail_account", "account_mail", ["account_id", "purpose"])
    op.create_index("ix_account_mail_delivery", "account_mail", ["sent", "available_at"])
