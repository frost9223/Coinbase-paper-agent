"""Add a one-to-one external identity mapping without rewriting existing accounts."""
import sqlalchemy as sa
from alembic import op

revision = "0003_identity_links"
down_revision = "0002_account_mail"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "identity_links",
        sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("issuer", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(36), nullable=False),
        sa.UniqueConstraint("issuer", "subject", name="uq_identity_provider_subject"),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE identity_links ENABLE ROW LEVEL SECURITY")
        op.execute("REVOKE ALL ON identity_links FROM PUBLIC")
