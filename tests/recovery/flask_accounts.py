"""Synthetic account seed and assertions for the isolated recovery clusters."""
import os
import re
import secrets
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa
from flask import Flask
from sqlalchemy.engine import URL
from werkzeug.security import generate_password_hash

import pre_beta
from backtest import backtest
from northsignal import install, invitations, private_db
from northsignal.db import accounts, identity_links, account_mail, beta_invitations, usage, events, migrate

ACCOUNT_ID = "a" * 32
EMAIL = "restore@example.invalid"
ACTIVE_EMAIL = "active@example.invalid"
ACTIVE_ID = "c" * 32
PENDING_EMAIL = "pending@example.invalid"
PENDING_ID = "d" * 32
PASSWORD = secrets.token_urlsafe(32)
SESSION_SECRET = secrets.token_urlsafe(48)
SUBJECT = "00000000-0000-4000-8000-000000000009"
INVITATIONS = sa.select(beta_invitations).order_by(beta_invitations.c.email_digest)


def socket_url(cluster, role):
    # All clusters disable TCP. Use the private socket created by the runner.
    return URL.create("postgresql+psycopg", username=role, database="fixture",
                      query={"host": str(cluster.sock), "port": "55432"})


def socket_engine(cluster, role):
    return sa.create_engine(socket_url(cluster, role), hide_parameters=True,
                            execution_options={"schema_translate_map": {None: private_db.SCHEMA}})


def seed_accounts(cluster):
    engine = pre_beta.previous_engine(socket_url(cluster, private_db.MIGRATION_ROLE))
    try:
        pre_beta.create_previous_schema(engine)
        with engine.begin() as conn:
            conn.execute(accounts.insert().values(id=ACCOUNT_ID, email=EMAIL,
                password_hash=generate_password_hash(PASSWORD), verified_at=123,
                premium_until=4102444800, session_version=7, stripe_customer="cus_fixture"))
            conn.execute(identity_links.insert().values(account_id=ACCOUNT_ID, issuer="fixture", subject=SUBJECT))
            conn.execute(accounts.insert().values(id=ACTIVE_ID, email=ACTIVE_EMAIL,
                password_hash=generate_password_hash(PASSWORD), verified_at=123))
            conn.execute(accounts.insert().values(id=PENDING_ID, email=PENDING_EMAIL,
                password_hash=generate_password_hash(PASSWORD), session_version=7))
            conn.execute(account_mail.insert().values(id="b" * 32, account_id=PENDING_ID, purpose="verify",
                session_version=7, expires_at=4102444800, available_at=123, sent=False))
            conn.execute(events.insert().values(id="evt_fixture", processed_at=123))
            conn.execute(usage.insert().values(scope="restore-fixture", ends=4102444800, count=3))
    finally:
        engine.dispose()


def account_snapshot(cluster, *, before_upgrade):
    revision = cluster.fixture("SELECT version_num FROM north_signal.alembic_version")
    assert revision == (pre_beta.PREVIOUS if before_upgrade else pre_beta.CURRENT)
    runtime = socket_engine(cluster, private_db.APP_ROLE)
    try:
        rows = pre_beta.snapshot(runtime, before_upgrade=before_upgrade)
        assert all(rows.values()), "Every previous account table needs synthetic data"
        if not before_upgrade:
            with runtime.connect() as conn:
                rows[beta_invitations.name] = conn.execute(INVITATIONS).all()
        return rows
    finally:
        runtime.dispose()


def upgrade_restored(cluster, original):
    """Exercise the actual private upgrade only on the independently restored copy."""
    assert account_snapshot(cluster, before_upgrade=True) == original, "Restore changed account records"
    owner = socket_engine(cluster, private_db.MIGRATION_ROLE)
    cluster.fixture("ALTER ROLE north_signal_migrator LOGIN")
    try:
        pre_beta.fail_upgrade(owner)
        assert account_snapshot(cluster, before_upgrade=True) == original, "Rollback changed account records"
        print("PASS: populated 0003 restore and failed 0004 upgrade preserved rows, grants and policies")
        migrate(owner, private=True)
    finally:
        owner.dispose()
        cluster.fixture("ALTER ROLE north_signal_migrator NOLOGIN")
    upgraded = account_snapshot(cluster, before_upgrade=False)
    invitation_rows = upgraded.pop(beta_invitations.name)
    assert not invitation_rows, "Upgrade enrolled an existing user"
    assert upgraded == original, "Upgrade changed account records"
    print("PASS: 0004 retry preserved all five tables and created an empty invitation table")


def verify_administrator_grant_drift(cluster):
    """A legitimate creator membership must not mask additional grants."""
    runtime = socket_engine(cluster, private_db.APP_ROLE)
    try:
        for role in (private_db.APP_ROLE, private_db.MIGRATION_ROLE):
            for recipient, flags in (
                ("postgres", "SET TRUE, INHERIT FALSE, ADMIN FALSE"),
                ("postgres", "SET FALSE, INHERIT TRUE, ADMIN FALSE"),
                ("authenticated", "SET FALSE, INHERIT FALSE, ADMIN TRUE"),
            ):
                cluster.fixture(f"GRANT {role} TO {recipient} WITH {flags}", "postgres")
                try:
                    with runtime.connect() as conn:
                        private_db.verify_grants(conn)
                except private_db.BoundaryError as exc:
                    if str(exc) != "Unexpected membership in a private database role.":
                        raise
                else:
                    raise AssertionError("Unexpected protected-role membership accepted")
                finally:
                    cluster.fixture(f"REVOKE {role} FROM {recipient} GRANTED BY postgres", "postgres")
        with runtime.connect() as conn:
            private_db.verify_grants(conn)
    finally:
        runtime.dispose()


@contextmanager
def recovery_app(cluster):
    """Use the same ephemeral signing key and the restricted role on both clusters."""
    runtime = socket_engine(cluster, private_db.APP_ROLE)
    try:
        app = Flask("recovery", root_path=str(Path(__file__).resolve().parents[2]),
                    instance_path=str(cluster.root))
        app.register_blueprint(backtest)
        app.add_url_rule("/paper", endpoint="dashboard", view_func=lambda: "Paper fixture")
        settings = {"NORTH_SESSION_SECRET": SESSION_SECRET, "NORTH_LOCAL_HTTP": "1",
                    "NORTH_BETA_INVITE_ONLY": "1", "NORTH_SAMPLE_ONLY": "1", "NORTH_MAIL_MODE": "local",
                    "NORTH_DB_SCHEMA": private_db.SCHEMA, "DATABASE_URL": str(runtime.url)}
        with patch.dict(os.environ, settings, clear=True), patch.object(private_db, "private_engine", return_value=runtime):
            install(app)
        app.testing = True
        yield app
    finally:
        runtime.dispose()


def seed_invitations(cluster):
    """Issue real synthetic grants before the dump. Only the pending code stays in memory."""
    with recovery_app(cluster) as app, app.app_context():
        db = app.extensions["north_db"]
        for email in (EMAIL, ACTIVE_EMAIL):
            with db.connect() as conn:
                member = conn.execute(sa.select(accounts).where(accounts.c.email == email)).mappings().one()
            assert invitations.redeem(member, invitations.issue(email))
        assert invitations.revoke(EMAIL)
        pending_code = invitations.issue(PENDING_EMAIL)
        with db.connect() as conn:
            rows = conn.execute(INVITATIONS).all()
        assert len(rows) == 3
        assert all((row.code_digest is None) == (row.accepted_at is not None) for row in rows)
        return rows, pending_code


def sign_in(app, email):
    client = app.test_client()
    assert client.get("/login").status_code == 200
    with client.session_transaction() as session:
        csrf = session["csrf"]
    login = client.post("/login", data={"csrf": csrf, "email": email, "password": PASSWORD})
    assert login.status_code == 303
    return client


def verify_accounts(cluster, invitation_rows):
    revision = cluster.fixture("SELECT version_num FROM north_signal.alembic_version")
    if revision != pre_beta.CURRENT:
        raise RuntimeError("Account migration revision mismatch")
    with recovery_app(cluster) as app:
        with app.extensions["north_db"].connect() as conn:
            private_db.schema_check(conn)
            private_db.verify_grants(conn)
            assert set(conn.scalars(sa.select(accounts.c.id))) == {ACCOUNT_ID, ACTIVE_ID, PENDING_ID}
            link = conn.execute(sa.select(identity_links)).mappings().one()
            assert (link["account_id"], link["issuer"], link["subject"]) == (ACCOUNT_ID, "fixture", SUBJECT)
            assert conn.execute(INVITATIONS).all() == invitation_rows, "Invitation records changed"
            mail = conn.execute(sa.select(account_mail)).mappings().one()
            assert (mail["id"], mail["account_id"], mail["session_version"], mail["sent"]) == (
                "b" * 32, PENDING_ID, 7, False)
            assert conn.execute(sa.select(events)).one() == ("evt_fixture", 123)
            assert conn.scalar(sa.select(usage.c.count).where(usage.c.scope == "restore-fixture")) == 3
            row = conn.execute(sa.select(accounts).where(accounts.c.id == ACCOUNT_ID)).mappings().one()
            assert (row["verified_at"], row["premium_until"], row["stripe_customer"]) == (123, 4102444800, "cus_fixture")

        with app.app_context():
            assert invitations.status(EMAIL) == "revoked"
            assert invitations.status(ACTIVE_EMAIL) == "active"
            assert invitations.status(PENDING_EMAIL) == "pending"
        revoked = sign_in(app, EMAIL)
        with revoked.session_transaction() as session:
            assert (session["account_id"], session["session_version"]) == (ACCOUNT_ID, 7)
        account = revoked.get("/account")
        assert account.status_code == 200 and b"<dd>Premium</dd>" in account.data
        active = sign_in(app, ACTIVE_EMAIL)
        assert b"<dd>Free</dd>" in active.get("/account").data
        # The plain GET checks the real access gate without running a market lookup.
        assert active.get("/backtest").status_code == 403
        with patch.dict(app.config, SAMPLE_ONLY=False):
            assert active.get("/backtest").status_code == 200
            assert revoked.get("/backtest").status_code == 403


def finish_pending_invitation(cluster, pending_code):
    """Consume the original queue and invitation only on the restored copy."""
    with recovery_app(cluster) as app:
        client = sign_in(app, PENDING_EMAIL)
        assert client.get("/account").status_code == 200
        with client.session_transaction() as session:
            csrf = session["csrf"]
        claim = {"csrf": csrf, "code": pending_code}
        assert client.post("/account/beta", data=claim).status_code == 403
        worker = app.test_cli_runner()
        assert worker.invoke(args=["deliver-account-mail"]).exit_code == 0
        inbox = app.config["MAIL_DIRECTORY"]
        message, = inbox.glob("*.eml")
        mail = BytesParser(policy=policy.default).parsebytes(message.read_bytes())
        assert mail["To"] == PENDING_EMAIL and mail["Subject"] == "Verify your North Signal email"
        code = re.search(r"\b[A-Z2-7]{4}(?:-[A-Z2-7]{4}){2}\b", mail.get_content())
        assert code, "Verification code missing from local mailbox"
        verify = client.post("/account/email/verify", data={"csrf": csrf, "code": code.group()})
        assert verify.status_code == 303
        with patch.dict(app.config, SAMPLE_ONLY=False):
            assert client.get("/backtest").status_code == 403
        assert client.post("/account/beta", data=claim).status_code == 303
        assert client.post("/account/beta", data=claim).status_code == 400
        assert client.get("/backtest").status_code == 403
        with patch.dict(app.config, SAMPLE_ONLY=False):
            assert client.get("/backtest").status_code == 200
            with app.app_context():
                assert invitations.revoke(PENDING_EMAIL)
            assert client.get("/backtest").status_code == 403
