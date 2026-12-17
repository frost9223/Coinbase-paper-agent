"""Add private invitation digests and grants without changing existing accounts."""
import sqlalchemy as sa
from alembic import op

revision = "0004_beta_invitations"
down_revision = "0003_identity_links"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "beta_invitations",
        sa.Column("email_digest", sa.String(64), primary_key=True),
        sa.Column("code_digest", sa.String(64)),
        sa.Column("issued_at", sa.BigInteger, nullable=False),
        sa.Column("expires_at", sa.BigInteger, nullable=False),
        sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id"), unique=True),
        sa.Column("accepted_at", sa.BigInteger),
        sa.Column("revoked_at", sa.BigInteger),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE beta_invitations ENABLE ROW LEVEL SECURITY")
        op.execute("REVOKE ALL ON beta_invitations FROM PUBLIC")
