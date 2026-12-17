"""Account storage. The paper ledger lives in the browser and has no DB model."""

import time
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from flask import current_app
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

metadata = sa.MetaData()
accounts = sa.Table(
    "accounts",
    metadata,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("email", sa.String(254), nullable=False, unique=True),
    sa.Column("password_hash", sa.Text, nullable=False),
    sa.Column("verified_at", sa.BigInteger),
    sa.Column("session_version", sa.Integer, nullable=False, server_default="0"),
    sa.Column("stripe_customer", sa.String(255), unique=True),
    sa.Column("checkout_session", sa.String(255)),
    sa.Column("premium_until", sa.BigInteger, nullable=False, server_default="0"),
    sa.Column("preview_until", sa.BigInteger, nullable=False, server_default="0"),
)
identity_links = sa.Table(
    "identity_links",
    metadata,
    sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("issuer", sa.String(255), nullable=False),
    sa.Column("subject", sa.String(36), nullable=False),
    sa.UniqueConstraint("issuer", "subject", name="uq_identity_provider_subject"),
)
beta_invitations = sa.Table(
    "beta_invitations",
    metadata,
    sa.Column("email_digest", sa.String(64), primary_key=True),
    sa.Column("code_digest", sa.String(64)),
    sa.Column("issued_at", sa.BigInteger, nullable=False),
    sa.Column("expires_at", sa.BigInteger, nullable=False),
    sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id"), unique=True),
    sa.Column("accepted_at", sa.BigInteger),
    sa.Column("revoked_at", sa.BigInteger),
)
account_mail = sa.Table(
    "account_mail",
    metadata,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id"), nullable=False),
    sa.Column("purpose", sa.String(10), nullable=False),
    sa.Column("session_version", sa.Integer, nullable=False),
    sa.Column("expires_at", sa.BigInteger, nullable=False),
    sa.Column("available_at", sa.BigInteger, nullable=False),
    sa.Column("sent", sa.Boolean, nullable=False),
)
usage = sa.Table(
    "usage_windows",
    metadata,
    sa.Column("scope", sa.String(80), primary_key=True),
    sa.Column("ends", sa.BigInteger, nullable=False),
    sa.Column("count", sa.Integer, nullable=False),
)
events = sa.Table(
    "billing_events",
    metadata,
    sa.Column("id", sa.String(255), primary_key=True),
    sa.Column("processed_at", sa.BigInteger, nullable=False),
)


def engine():
    return current_app.extensions["north_db"]


def migrate(db, revision="head", *, private=False):
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    with db.begin() as conn:
        if private:
            from . import private_db
            if revision != "head":
                raise private_db.BoundaryError("Private migrations must target head.")
            private_db.prepare_migration(conn)
            cfg.attributes["version_table_schema"] = private_db.SCHEMA
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, revision)
        if private:
            private_db.secure_migration(conn)


def reserve(scope, limit, seconds):
    """Atomically reserve a fixed-window attempt across workers on SQLite or Postgres."""
    now = int(time.time())
    ends = now - now % seconds + seconds
    db = engine()
    insert = pg_insert if db.dialect.name == "postgresql" else sqlite_insert
    stmt = insert(usage).values(scope=scope, ends=ends, count=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=[usage.c.scope],
        set_={"ends": ends, "count": sa.case((usage.c.ends <= now, 1), else_=usage.c.count + 1)},
        where=sa.or_(usage.c.ends <= now, usage.c.count < limit),
    )
    with db.begin() as conn:
        conn.execute(usage.delete().where(usage.c.ends <= now))
        return conn.scalar(stmt.returning(usage.c.count)) is not None
