"""Synthetic account seed and assertions for the isolated recovery clusters."""
import os
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa
from flask import Flask
from sqlalchemy.engine import URL
from werkzeug.security import generate_password_hash

from backtest import backtest
from northsignal import install, private_db
from northsignal.db import accounts, identity_links, account_mail, beta_invitations, usage, events, migrate

ACCOUNT_ID = "a" * 32
EMAIL = "restore@example.invalid"
PASSWORD = "disposable restore fixture"
SUBJECT = "00000000-0000-4000-8000-000000000009"
INVITATION = dict(email_digest="c" * 64, code_digest=None, issued_at=120, expires_at=150,
                  account_id=ACCOUNT_ID, accepted_at=130, revoked_at=140)


def socket_engine(cluster, role):
    # Both clusters disable TCP; use the private socket created by the runner.
    url = URL.create("postgresql+psycopg", username=role, database="fixture",
                     query={"host": str(cluster.sock), "port": "55432"})
    return sa.create_engine(url, execution_options={"schema_translate_map": {None: private_db.SCHEMA}})


def seed_accounts(cluster):
    engine = socket_engine(cluster, private_db.MIGRATION_ROLE)
    try:
        migrate(engine, private=True)
        with engine.begin() as conn:
            conn.execute(accounts.insert().values(id=ACCOUNT_ID, email=EMAIL,
                password_hash=generate_password_hash(PASSWORD), verified_at=123,
                premium_until=4102444800, session_version=7, stripe_customer="cus_fixture"))
            conn.execute(identity_links.insert().values(account_id=ACCOUNT_ID, issuer="fixture", subject=SUBJECT))
            conn.execute(beta_invitations.insert().values(**INVITATION))
            conn.execute(account_mail.insert().values(id="b"*32, account_id=ACCOUNT_ID, purpose="verify",
                session_version=7, expires_at=4102444800, available_at=123, sent=False))
            conn.execute(events.insert().values(id="evt_fixture", processed_at=123))
            conn.execute(usage.insert().values(scope="restore-fixture", ends=4102444800, count=3))
    finally:
        engine.dispose()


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


def verify_accounts(cluster):
    revision = cluster.fixture("SELECT version_num FROM north_signal.alembic_version")
    if revision != "0004_beta_invitations":
        raise RuntimeError("Account migration revision mismatch")
    runtime = socket_engine(cluster, private_db.APP_ROLE)
    with ExitStack() as cleanup:
        cleanup.callback(runtime.dispose)
        with runtime.connect() as conn:
            private_db.schema_check(conn)
            private_db.verify_grants(conn)
            link = conn.execute(sa.select(identity_links)).mappings().one()
            assert (link["account_id"], link["issuer"], link["subject"]) == (ACCOUNT_ID, "fixture", SUBJECT)
            assert conn.execute(sa.select(beta_invitations)).mappings().one() == INVITATION
            mail = conn.execute(sa.select(account_mail)).mappings().one()
            assert (mail["id"], mail["account_id"], mail["session_version"], mail["sent"]) == ("b"*32, ACCOUNT_ID, 7, False)
            assert conn.execute(sa.select(events)).one() == ("evt_fixture", 123)
            assert conn.scalar(sa.select(usage.c.count).where(usage.c.scope == "restore-fixture")) == 3
            row = conn.execute(sa.select(accounts)).mappings().one()
            assert (row["verified_at"], row["premium_until"], row["stripe_customer"]) == (123, 4102444800, "cus_fixture")

        app = Flask("recovery", root_path=str(Path(__file__).resolve().parents[2]),
                    instance_path=str(cluster.root))
        app.register_blueprint(backtest)
        app.add_url_rule("/paper", endpoint="dashboard", view_func=lambda: "Paper fixture")
        settings = {"NORTH_SESSION_SECRET": "recovery-test-session-key-" * 2, "NORTH_LOCAL_HTTP": "1",
                    "NORTH_DB_SCHEMA": private_db.SCHEMA, "DATABASE_URL": str(runtime.url)}
        with patch.dict(os.environ, settings, clear=True), patch.object(private_db, "private_engine", return_value=runtime):
            install(app)
        app.testing = True
        client = app.test_client()
        assert client.get("/login").status_code == 200
        with client.session_transaction() as session:
            csrf = session["csrf"]
        login = client.post("/login", data={"csrf": csrf, "email": EMAIL, "password": PASSWORD})
        assert login.status_code == 303
        with client.session_transaction() as session:
            assert (session["account_id"], session["session_version"]) == (ACCOUNT_ID, 7)
        account = client.get("/account")
        assert account.status_code == 200 and b"<dd>Premium</dd>" in account.data
