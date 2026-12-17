"""Private database boundary tests. PostgreSQL tests use only a disposable loopback fixture."""
import hashlib
import hmac
import json
import os
import re
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from flask import Flask

import sqlalchemy as sa
from sqlalchemy.engine import URL, make_url

from northsignal import account_mail as mail_worker, analytics, install
from northsignal import private_db as p
from backtest import backtest
from northsignal.db import accounts, identity_links, migrate, usage, events, account_mail, beta_invitations
from tests.recovery import pre_beta


class PrivateConfigTests(unittest.TestCase):
    def url(self, username=p.APP_ROLE, **changes):
        values = dict(drivername="postgresql+psycopg", username=username, password="fixture-only",
                      host="db.example.invalid", port=5432, database="postgres",
                      query={"sslmode": "verify-full", "sslrootcert": "/fixture/ca.crt"})
        values.update(changes)
        return URL.create(**values)

    def test_private_connection_requires_verified_tls_and_separate_role(self):
        self.assertEqual(p.checked_url(self.url(), p.APP_ROLE).username, p.APP_ROLE)
        for url in (
            self.url(username="postgres"),
            self.url(username=p.MIGRATION_ROLE),
            self.url(query={"sslmode": "require"}),
            self.url(query={"sslmode": "verify-full"}),
            self.url(port=6543),
            self.url(query={"sslmode": "verify-full", "sslrootcert": "/ca", "options": "-c search_path=public"}),
            self.url(password=None),
            "sqlite:///local.sqlite",
        ):
            with self.subTest(url_type=str(type(url))):
                with self.assertRaises(p.BoundaryError):
                    p.checked_url(url, p.APP_ROLE)

    def test_migration_targets_must_match(self):
        for changes in ({"host": "other.example.invalid"}, {"database": "other"}):
            with self.assertRaises(p.BoundaryError):
                p.migration_engine(self.url(), self.url(username=p.MIGRATION_ROLE, **changes))
        with self.assertRaises(p.BoundaryError):
            p.migration_engine(
                self.url(username=p.APP_ROLE + ".project_a"),
                self.url(username=p.MIGRATION_ROLE + ".project_b"),
            )
        with self.assertRaises(p.BoundaryError):
            p.checked_url(self.url(), p.APP_ROLE, require_tls=False)
        db = p.migration_engine(self.url(), self.url(username=p.MIGRATION_ROLE))
        self.addCleanup(db.dispose)
        self.assertEqual(db.url.username, p.MIGRATION_ROLE)
        self.assertIsInstance(db.pool, sa.pool.NullPool)

    def test_private_install_rejects_missing_or_invalid_database(self):
        for value in ("", "sqlite:///must-not-create.sqlite3"):
            with self.subTest(value=value), patch.dict(
                os.environ, {"NORTH_DB_SCHEMA": p.SCHEMA, "DATABASE_URL": value}, clear=True
            ):
                with self.assertRaises(p.BoundaryError):
                    install(Flask("web"))

    def test_private_engine_qualifies_all_unqualified_models(self):
        db = p.private_engine(self.url())
        self.addCleanup(db.dispose)
        self.assertEqual(db.get_execution_options()["schema_translate_map"], {None: p.SCHEMA})


@unittest.skipUnless(os.getenv("NORTH_TEST_PG_URL"), "Requires disposable PostgreSQL fixture")
class PrivatePostgresTests(unittest.TestCase):
    def setUp(self):
        url = make_url(os.environ["NORTH_TEST_PG_URL"])
        self.assertIn(url.host, ("127.0.0.1", "localhost"))
        # This suite must never run on a hosted or shared database.
        self.assertEqual(url.database, "north_test")
        self.assertEqual(url.username, "north_test")
        self.admin = sa.create_engine(url, hide_parameters=True)
        self.addCleanup(self.admin.dispose)
        self.roles = []
        self.created_schema = False
        self.engines = []
        self.addCleanup(self.clean)
        self.password = uuid.uuid4().hex
        with self.admin.begin() as c:
            self.assertFalse(c.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname='north_signal')")))
            for role in (p.APP_ROLE, p.MIGRATION_ROLE, *p.CLIENT_ROLES):
                self.assertFalse(c.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=:role)"), {"role": role}))
            for role in (p.APP_ROLE, p.MIGRATION_ROLE, *p.CLIENT_ROLES):
                # Constants and a random synthetic hexadecimal password, never live credentials.
                c.exec_driver_sql(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD '{self.password}'")
                self.roles.append(role)
            c.exec_driver_sql("CREATE SCHEMA north_signal AUTHORIZATION north_signal_migrator")
            self.created_schema = True
            c.exec_driver_sql("REVOKE ALL ON SCHEMA north_signal FROM PUBLIC")
        self.urls = {role: url.set(username=role, password=self.password) for role in self.roles}
        self.owner = p.migration_engine(self.urls[p.APP_ROLE], self.urls[p.MIGRATION_ROLE], require_tls=False)
        self.runtime = p.private_engine(self.urls[p.APP_ROLE], require_tls=False)
        self.engines.extend((self.owner, self.runtime))

    def clean(self):
        for db in self.engines:
            db.dispose()
        if self.created_schema or self.roles:
            with self.admin.begin() as c:
                if self.created_schema:
                    c.exec_driver_sql("DROP SCHEMA IF EXISTS north_signal CASCADE")
                for role in reversed(self.roles):
                    c.exec_driver_sql(f"DROP ROLE IF EXISTS {role}")

    def test_storage_report_waits_for_a_successful_private_checkout(self):
        # The loopback role uses the real private engine. Only the project
        # classification is mocked because the fixture is not a hosted service.
        with patch.object(p, "account_store_status", return_value="same-project"), patch("builtins.print") as out:
            p.report_account_store(self.runtime, "")
            out.assert_called_once_with("Account storage check: same-project", flush=True)
            out.reset_mock()
            with self.assertRaises(sa.exc.OperationalError):
                with self.runtime.connect():
                    pass
            out.assert_not_called()
            migrate(self.owner, private=True)
            for _ in range(2):
                with self.runtime.connect() as conn:
                    self.assertFalse(conn.in_transaction())
            out.assert_called_once_with("Account storage check: private connection verified", flush=True)

    def test_storage_report_cannot_block_startup_or_checkout_if_output_closes(self):
        migrate(self.owner, private=True)
        with (
            patch.object(p, "account_store_status", return_value="same-project"),
            patch("builtins.print", side_effect=BrokenPipeError) as out,
        ):
            p.report_account_store(self.runtime, "")
            with self.runtime.connect() as conn:
                self.assertEqual(conn.scalar(sa.select(sa.literal(1))), 1)
            self.assertEqual(out.call_count, 2)

    def test_private_migration_isolated_roles_and_repeatable(self):
        with self.assertRaises(sa.exc.OperationalError):
            with self.runtime.connect():
                pass
        migrate(self.owner, private=True)
        account_id = uuid.uuid4().hex
        with self.runtime.begin() as c:
            c.execute(accounts.insert().values(id=account_id, email="fixture@example.invalid", password_hash="fixture"))
            c.execute(identity_links.insert().values(account_id=account_id, issuer="fixture", subject=str(uuid.uuid4())))
            c.execute(beta_invitations.insert().values(
                email_digest="a" * 64, code_digest="b" * 64, issued_at=1, expires_at=100))
            c.execute(beta_invitations.update().where(beta_invitations.c.email_digest == "a" * 64)
                      .values(account_id=account_id, accepted_at=2, code_digest=None))
            c.execute(usage.insert().values(scope="fixture", ends=123, count=1))
            c.execute(events.insert().values(id="fixture", processed_at=1))
            c.execute(account_mail.insert().values(id=uuid.uuid4().hex, account_id=account_id,
                purpose="verify", session_version=0, expires_at=100, available_at=1, sent=False))
        migrate(self.owner, private=True)
        with self.runtime.connect() as c:
            self.assertEqual(c.scalar(sa.select(accounts.c.id)), account_id)
            self.assertEqual(c.scalar(sa.select(identity_links.c.account_id)), account_id)
            self.assertEqual(c.scalar(sa.select(beta_invitations.c.account_id)), account_id)
        with self.admin.connect() as c:
            self.assertEqual(set(sa.inspect(c).get_table_names(schema=p.SCHEMA)), p.TABLES)
            self.assertFalse(set(sa.inspect(c).get_table_names(schema="public")) & p.TABLES)
            self.assertEqual(c.scalar(sa.text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='north_signal' AND c.relkind='r' AND c.relrowsecurity")), len(p.TABLES))
        for role in p.CLIENT_ROLES:
            db = sa.create_engine(self.urls[role], hide_parameters=True)
            self.engines.append(db)
            with self.assertRaises(sa.exc.DBAPIError):
                with db.begin() as c:
                    c.exec_driver_sql("SELECT * FROM north_signal.accounts")
        for statement in (
            "CREATE TABLE north_signal.unauthorized (id integer)",
            "DELETE FROM north_signal.accounts",
            "DELETE FROM north_signal.beta_invitations WHERE false",
            "SELECT * FROM north_signal.alembic_version",
        ):
            with self.subTest(statement=statement):
                with self.assertRaises(sa.exc.DBAPIError):
                    with self.runtime.begin() as c:
                        c.exec_driver_sql(statement)

    def test_private_0003_compatibility_still_checks_policies_and_grants(self):
        # Reproduce the previous release's layout on this disposable schema.
        old = pre_beta.previous_engine(self.urls[p.MIGRATION_ROLE])
        self.engines.append(old)
        pre_beta.create_previous_schema(old)
        compat = p.private_engine(self.urls[p.APP_ROLE], require_tls=False, allow_pre_beta=True)
        self.engines.append(compat)
        with compat.begin() as c:
            c.execute(accounts.insert().values(id="a"*32, email="old@example.invalid", password_hash="fixture"))
        with self.assertRaises(sa.exc.OperationalError):
            with self.runtime.connect():
                pass
        before = pre_beta.snapshot(compat, before_upgrade=True)
        pre_beta.fail_upgrade(self.owner)
        with self.owner.connect() as c:
            self.assertEqual(c.execute(pre_beta.REVISION).scalar_one(), pre_beta.PREVIOUS)
        self.assertTrue(pre_beta.snapshot(compat, before_upgrade=True) == before,
                        "The failed invitation upgrade changed an existing record")
        with old.begin() as c:
            c.exec_driver_sql("ALTER POLICY north_signal_backend ON accounts USING (false)")
        with self.assertRaises(sa.exc.OperationalError):
            with compat.connect():
                pass
        with old.begin() as c:
            c.exec_driver_sql("ALTER POLICY north_signal_backend ON accounts USING (true)")
            c.exec_driver_sql("REVOKE UPDATE ON accounts FROM north_signal_app")
        with self.assertRaises(sa.exc.OperationalError):
            with compat.connect():
                pass
        migrate(self.owner, private=True)
        with self.owner.connect() as c:
            self.assertEqual(c.execute(pre_beta.REVISION).scalar_one(), pre_beta.CURRENT)
        self.assertTrue(pre_beta.snapshot(self.runtime, before_upgrade=False) == before,
                        "The invitation upgrade changed an existing record")
        for runtime in (compat, self.runtime):
            with runtime.connect() as c:
                self.assertEqual(c.scalar(sa.select(accounts.c.id)), "a"*32)
                self.assertIsNone(c.scalar(sa.select(beta_invitations.c.email_digest)))

    def test_migration_refuses_public_legacy_tables_without_writes(self):
        for table in ("accounts", "beta_invitations"):
            with self.admin.begin() as c:
                c.exec_driver_sql(f"CREATE TABLE public.{table} (id integer)")
            try:
                with self.assertRaises(p.BoundaryError):
                    migrate(self.owner, private=True)
                with self.admin.connect() as c:
                    self.assertEqual(sa.inspect(c).get_table_names(schema=p.SCHEMA), [])
                    self.assertIn(table, sa.inspect(c).get_table_names(schema="public"))
            finally:
                with self.admin.begin() as c:
                    c.exec_driver_sql(f"DROP TABLE public.{table}")


    def test_protected_role_memberships_block_runtime_and_migration(self):
        migrate(self.owner, private=True)
        for role in (p.APP_ROLE, p.MIGRATION_ROLE):
            with self.subTest(role=role):
                with self.admin.begin() as conn:
                    conn.exec_driver_sql(f"GRANT {role} TO authenticated")
                try:
                    with self.assertRaises(sa.exc.OperationalError):
                        with self.runtime.connect():
                            pass
                    with self.assertRaises(p.BoundaryError):
                        migrate(self.owner, private=True)
                finally:
                    with self.admin.begin() as conn:
                        conn.exec_driver_sql(f"REVOKE {role} FROM authenticated")
                with self.runtime.connect() as conn:
                    self.assertEqual(conn.scalar(sa.text("SELECT current_user")), p.APP_ROLE)

    def test_private_runtime_detects_permission_drift(self):
        migrate(self.owner, private=True)
        with self.admin.begin() as c:
            c.exec_driver_sql("GRANT UPDATE (email) ON north_signal.accounts TO authenticated")
        with self.assertRaises(sa.exc.OperationalError):
            with self.runtime.connect():
                pass
        with self.admin.begin() as c:
            c.exec_driver_sql("REVOKE UPDATE (email) ON north_signal.accounts FROM authenticated")
        with self.runtime.connect() as c:
            self.assertEqual(c.scalar(sa.select(sa.func.count()).select_from(accounts)), 0)
        with self.admin.begin() as c:
            c.exec_driver_sql("ALTER TABLE north_signal.accounts DISABLE ROW LEVEL SECURITY")
        with self.assertRaises(sa.exc.OperationalError):
            with self.runtime.connect():
                pass
        migrate(self.owner, private=True)
        with self.runtime.connect() as c:
            self.assertEqual(c.scalar(sa.select(sa.func.count()).select_from(accounts)), 0)

    def test_private_migration_refuses_unexpected_objects(self):
        with self.owner.begin() as c:
            c.exec_driver_sql("CREATE TABLE north_signal.unexpected (id integer)")
        with self.assertRaises(p.BoundaryError):
            migrate(self.owner, private=True)
        with self.admin.connect() as c:
            self.assertEqual(sa.inspect(c).get_table_names(schema=p.SCHEMA), ["unexpected"])

    def test_account_persists_after_runtime_pool_recreation(self):
        migrate(self.owner, private=True)
        account_id = uuid.uuid4().hex
        with self.runtime.begin() as c:
            c.execute(accounts.insert().values(
                id=account_id, email="restart@example.invalid", password_hash="fixture",
                verified_at=1, premium_until=123456789, stripe_customer="cus_fixture",
            ))
        self.runtime.dispose()
        restarted = p.private_engine(self.urls[p.APP_ROLE], require_tls=False)
        self.engines.append(restarted)
        with restarted.connect() as c:
            row = c.execute(sa.select(accounts).where(accounts.c.id == account_id)).mappings().one()
        self.assertEqual(row["premium_until"], 123456789)
        self.assertEqual(row["stripe_customer"], "cus_fixture")
        self.assertEqual(row["verified_at"], 1)


    def private_app(self):
        """Exercise the real install/route code with a disposable restricted role."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        app = Flask("web", instance_path=directory.name)
        app.register_blueprint(backtest)
        # Only the account/research/billing routes are under test; no market calls.
        app.add_url_rule("/paper", endpoint="dashboard", view_func=lambda: "Paper fixture")
        factory = p.private_engine

        def fixture_engine(value, *, allow_pre_beta=False):
            # The sole TLS exception is the already validated loopback test URL.
            self.assertEqual(make_url(value), self.urls[p.APP_ROLE])
            return factory(value, require_tls=False, allow_pre_beta=allow_pre_beta)

        with patch.dict(os.environ, {
            "NORTH_DB_SCHEMA": p.SCHEMA,
            "DATABASE_URL": self.urls[p.APP_ROLE].render_as_string(hide_password=False),
            "NORTH_SESSION_SECRET": "disposable-session-key-" * 3,
            "NORTH_LOCAL_HTTP": "1",
            "NORTH_MAIL_MODE": "local",
            "NORTH_AI_ENABLED": "0",
            "NORTH_IDENTITY_BRIDGE": "0",
            "NORTH_IDENTITY_APPLE": "0",
            "NORTH_STRIPE_TEST": "0",
        }, clear=True), patch.object(p, "private_engine", side_effect=fixture_engine):
            install(app)
        app.testing = True
        engine = app.extensions["north_db"]
        self.engines.append(engine)
        self.assertEqual(engine.get_execution_options()["schema_translate_map"], {None: p.SCHEMA})
        return app

    def csrf(self, client, path):
        page = client.get(path)
        self.assertEqual(page.status_code, 200)
        return re.search(rb'name="csrf" value="([^"]+)"', page.data).group(1).decode()

    def register_private(self, client):
        email = "private-flow@example.invalid"
        password = "disposable fixture passphrase"
        response = client.post("/register", data={
            "email": email, "password": password, "csrf": self.csrf(client, "/register"),
        })
        self.assertEqual(response.status_code, 303)
        return email, password

    def test_private_flask_account_and_subscription_flow(self):
        migrate(self.owner, private=True)
        app = self.private_app()
        client = app.test_client()
        engine = app.extensions["north_db"]
        with engine.connect() as conn:
            self.assertEqual(conn.scalar(sa.text("SELECT current_user")), p.APP_ROLE)
        self.assertEqual(client.get("/account").status_code, 302)
        with patch("northsignal.analytics.historical_prices") as fetch:
            self.assertEqual(client.get("/analytics?source=coinbase").status_code, 403)
            fetch.assert_not_called()
        email, password = self.register_private(client)
        self.assertEqual(client.get("/account").status_code, 200)
        with app.app_context():
            self.assertEqual(mail_worker.deliver_batch(), 1)
        messages = list(Path(app.config["MAIL_DIRECTORY"]).glob("*.eml"))
        self.assertEqual(len(messages), 1)
        code = re.search(r"code is ([A-Z2-7-]+)", messages[0].read_text()).group(1)
        self.assertEqual(client.post("/account/email/verify", data={
            "csrf": self.csrf(client, "/account"), "code": code,
        }).status_code, 303)
        self.assertIn(b"Email verified.", client.get("/account").data)
        self.assertEqual(client.post("/logout", data={
            "csrf": self.csrf(client, "/account"),
        }).status_code, 303)
        self.assertEqual(client.post("/login", data={
            "email": email, "password": password, "csrf": self.csrf(client, "/login"),
        }).status_code, 303)
        self.assertEqual(client.get("/strategy-lab?source=coinbase").status_code, 403)
        self.assertEqual(client.post("/billing/checkout").status_code, 503)

        # Entirely synthetic sandbox event; no Stripe or Coinbase network calls.
        app.config.update(
            BILLING_TEST_ENABLED=True, STRIPE_KEY="sk_test_fixture",
            STRIPE_SIGNING_SECRET="whsec_fixture", STRIPE_PRICE="price_fixture",
            PUBLIC_ORIGIN="http://localhost:5000",
        )
        with engine.begin() as conn:
            conn.execute(accounts.update().where(accounts.c.email == email).values(
                stripe_customer="cus_private_fixture"))
        api = MagicMock()
        subscription = {
            "status": "active", "customer": "cus_private_fixture", "livemode": False,
            "items": {"data": [{"price": {"id": "price_fixture"},
                                "current_period_end": int(time.time()) + 600}]},
        }
        api.subscriptions.list.return_value.auto_paging_iter.return_value = [subscription]

        def webhook(event_id):
            stamp = int(time.time())
            payload = json.dumps({
                "id": event_id, "object": "event", "type": "customer.subscription.updated",
                "livemode": False, "created": stamp,
                "data": {"object": {"customer": "cus_private_fixture"}},
            }).encode()
            digest = hmac.new(b"whsec_fixture", str(stamp).encode() + b"." + payload,
                              hashlib.sha256).hexdigest()
            return client.post("/billing/webhook", data=payload, content_type="application/json",
                               headers={"Stripe-Signature": f"t={stamp},v1={digest}"})

        with patch("northsignal.billing.service", return_value=api):
            self.assertEqual(webhook("evt_private_grant").status_code, 204)
            self.assertEqual(webhook("evt_private_grant").status_code, 204)
            self.assertEqual(api.subscriptions.list.call_count, 1)
            self.assertIn(b"Premium", client.get("/account").data)
            sample = analytics.snapshot("sample", "BTC-USD", 120, analytics.SAMPLE_END)
            with patch("northsignal.research.analytics.snapshot", return_value=sample) as snapshot:
                self.assertEqual(client.get("/analytics?source=coinbase").status_code, 200)
                self.assertEqual(snapshot.call_args.args[0], "coinbase")
            subscription["status"] = "canceled"
            self.assertEqual(webhook("evt_private_revoke").status_code, 204)
            self.assertEqual(client.get("/analytics?source=coinbase").status_code, 403)
        with engine.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(events)), 2)

        # Recovery rotates the old session and preserves the account identity.
        old_cookie = client.get_cookie("north_session").value
        self.assertEqual(client.post("/forgot-password", data={
            "email": email, "csrf": self.csrf(client, "/forgot-password"),
        }).status_code, 200)
        with app.app_context():
            self.assertEqual(mail_worker.deliver_batch(), 1)
        resets = [item.read_text() for item in Path(app.config["MAIL_DIRECTORY"]).glob("*.eml")
                  if "Subject: Reset" in item.read_text()]
        self.assertEqual(len(resets), 1)
        code = re.search(r"code is ([A-Z2-7-]+)", resets[0]).group(1)
        new_password = "new disposable fixture passphrase"
        self.assertEqual(client.post("/reset-password", data={
            "csrf": self.csrf(client, "/reset-password"), "email": email,
            "code": code, "password": new_password,
        }).status_code, 200)
        old_client = app.test_client()
        old_client.set_cookie("north_session", old_cookie)
        self.assertEqual(old_client.get("/account").status_code, 302)
        self.assertEqual(client.post("/login", data={
            "csrf": self.csrf(client, "/login"), "email": email, "password": password,
        }).status_code, 401)
        self.assertEqual(client.post("/login", data={
            "csrf": self.csrf(client, "/login"), "email": email, "password": new_password,
        }).status_code, 303)
        with engine.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(accounts.c.session_version).where(
                accounts.c.email == email)), 1)

    def test_private_flask_fails_closed_without_sqlite_fallback(self):
        app = self.private_app()
        client = app.test_client()
        engine = app.extensions["north_db"]

        def register():
            return client.post("/register", data={
                "email": "blocked@example.invalid", "password": "disposable fixture passphrase",
                "csrf": self.csrf(client, "/register"),
            })

        self.assertEqual(register().status_code, 503)
        self.assertIs(app.extensions["north_db"], engine)
        self.assertEqual(client.get("/pricing").status_code, 200)
        migrate(self.owner, private=True)
        self.register_private(client)
        with self.admin.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON north_signal.accounts FROM north_signal_app")
        try:
            response = client.get("/account")
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(b"postgresql", response.data)
            self.assertNotIn(b"private-flow@example.invalid", response.data)
            self.assertIs(app.extensions["north_db"], engine)
            self.assertEqual(app.extensions["north_db"].dialect.name, "postgresql")
            self.assertEqual(list(Path(app.instance_path).glob("*.sqlite*")), [])
        finally:
            migrate(self.owner, private=True)
        self.assertEqual(client.get("/account").status_code, 200)

    def test_private_migration_rolls_back_schema_grants_and_existing_data(self):
        secure = p.secure_migration

        def fail_after_hardening(conn):
            secure(conn)
            raise p.BoundaryError("Injected disposable migration failure")

        with patch.object(p, "secure_migration", side_effect=fail_after_hardening):
            with self.assertRaisesRegex(p.BoundaryError, "Injected"):
                migrate(self.owner, private=True)
        with self.admin.connect() as conn:
            self.assertEqual(sa.inspect(conn).get_table_names(schema=p.SCHEMA), [])
            self.assertFalse(conn.scalar(sa.text(
                "SELECT has_schema_privilege('north_signal_app', 'north_signal', 'USAGE')")))
        migrate(self.owner, private=True)
        account_id = uuid.uuid4().hex
        with self.runtime.begin() as conn:
            conn.execute(accounts.insert().values(
                id=account_id, email="rollback@example.invalid", password_hash="fixture",
                premium_until=12345))
        with self.owner.connect() as conn:
            revision = conn.scalar(sa.text("SELECT version_num FROM north_signal.alembic_version"))

        def fail_after_changes(conn):
            secure(conn)
            conn.execute(sa.text("UPDATE north_signal.accounts SET premium_until=0"))
            conn.execute(sa.text("UPDATE north_signal.alembic_version SET version_num='injected'"))
            conn.exec_driver_sql("REVOKE SELECT ON north_signal.accounts FROM north_signal_app")
            raise p.BoundaryError("Injected disposable migration failure")

        with patch.object(p, "secure_migration", side_effect=fail_after_changes):
            with self.assertRaisesRegex(p.BoundaryError, "Injected"):
                migrate(self.owner, private=True)
        with self.owner.connect() as conn:
            self.assertEqual(conn.scalar(sa.text(
                "SELECT version_num FROM north_signal.alembic_version")), revision)
        with self.runtime.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(accounts.c.premium_until).where(
                accounts.c.id == account_id)), 12345)

    def test_private_boundary_rejects_unexpected_routines(self):
        migrate(self.owner, private=True)
        with self.owner.begin() as conn:
            conn.exec_driver_sql(
                "CREATE FUNCTION north_signal.unexpected() RETURNS integer "
                "LANGUAGE sql AS 'SELECT 1'")
        with self.assertRaises(sa.exc.OperationalError):
            with self.runtime.connect():
                pass
        with self.assertRaises(p.BoundaryError):
            migrate(self.owner, private=True)
        with self.owner.begin() as conn:
            conn.exec_driver_sql("DROP FUNCTION north_signal.unexpected()")
        with self.runtime.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(accounts)), 0)

    def test_private_boundary_rejects_grants_to_unlisted_roles(self):
        migrate(self.owner, private=True)
        extra = "north_test_extra_" + uuid.uuid4().hex[:12]
        with self.admin.begin() as conn:
            conn.exec_driver_sql(f"CREATE ROLE {extra} NOLOGIN")
        try:
            # Exercise each independent ACL path, not a combined grant that
            # might only prove that the first of three checks works.
            for privilege, target in (
                ("USAGE", "SCHEMA north_signal"),
                ("SELECT", "TABLE north_signal.accounts"),
                ("SELECT (email)", "TABLE north_signal.accounts"),
            ):
                with self.subTest(privilege=privilege, target=target):
                    with self.owner.begin() as conn:
                        conn.exec_driver_sql(f"GRANT {privilege} ON {target} TO {extra}")
                    try:
                        with self.assertRaises(sa.exc.OperationalError):
                            with self.runtime.connect():
                                pass
                        with self.assertRaises(p.BoundaryError):
                            migrate(self.owner, private=True)
                    finally:
                        with self.owner.begin() as conn:
                            conn.exec_driver_sql(f"REVOKE {privilege} ON {target} FROM {extra}")
        finally:
            with self.admin.begin() as conn:
                conn.exec_driver_sql(f"DROP ROLE {extra}")
        with self.runtime.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(accounts)), 0)


    def test_private_boundary_rejects_trigger_from_outside_schema(self):
        migrate(self.owner, private=True)
        name = "north_test_trigger_" + uuid.uuid4().hex[:12]
        with self.admin.begin() as conn:
            conn.exec_driver_sql(
                f"CREATE FUNCTION public.{name}() RETURNS trigger "
                "LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END;'")
            conn.exec_driver_sql(
                f"CREATE TRIGGER {name} BEFORE INSERT ON north_signal.accounts "
                f"FOR EACH ROW EXECUTE FUNCTION public.{name}()")
        try:
            with self.assertRaises(sa.exc.OperationalError):
                with self.runtime.connect():
                    pass
            with self.assertRaises(p.BoundaryError):
                migrate(self.owner, private=True)
        finally:
            with self.admin.begin() as conn:
                conn.exec_driver_sql(f"DROP TRIGGER {name} ON north_signal.accounts")
                conn.exec_driver_sql(f"DROP FUNCTION public.{name}()")
        with self.runtime.connect() as conn:
            self.assertEqual(conn.scalar(sa.select(sa.func.count()).select_from(accounts)), 0)
