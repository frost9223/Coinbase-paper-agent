"""Private database boundary tests. PostgreSQL tests use only a disposable loopback fixture."""
import os
import unittest
import uuid

import sqlalchemy as sa
from sqlalchemy.engine import URL, make_url

from northsignal import private_db as p
from northsignal.db import accounts, identity_links, migrate, usage, events, account_mail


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

    def test_private_migration_isolated_roles_and_repeatable(self):
        with self.assertRaises(sa.exc.OperationalError):
            with self.runtime.connect():
                pass
        migrate(self.owner, private=True)
        account_id = uuid.uuid4().hex
        with self.runtime.begin() as c:
            c.execute(accounts.insert().values(id=account_id, email="fixture@example.invalid", password_hash="fixture"))
            c.execute(identity_links.insert().values(account_id=account_id, issuer="fixture", subject=str(uuid.uuid4())))
            c.execute(usage.insert().values(scope="fixture", ends=123, count=1))
            c.execute(events.insert().values(id="fixture", processed_at=1))
            c.execute(account_mail.insert().values(id=uuid.uuid4().hex, account_id=account_id,
                purpose="verify", session_version=0, expires_at=100, available_at=1, sent=False))
        migrate(self.owner, private=True)
        with self.runtime.connect() as c:
            self.assertEqual(c.scalar(sa.select(accounts.c.id)), account_id)
            self.assertEqual(c.scalar(sa.select(identity_links.c.account_id)), account_id)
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
            "SELECT * FROM north_signal.alembic_version",
        ):
            with self.subTest(statement=statement):
                with self.assertRaises(sa.exc.DBAPIError):
                    with self.runtime.begin() as c:
                        c.exec_driver_sql(statement)

    def test_migration_refuses_public_legacy_tables_without_writes(self):
        with self.admin.begin() as c:
            c.exec_driver_sql("CREATE TABLE public.accounts (id integer)")
        try:
            with self.assertRaises(p.BoundaryError):
                migrate(self.owner, private=True)
            with self.admin.connect() as c:
                self.assertEqual(sa.inspect(c).get_table_names(schema=p.SCHEMA), [])
                self.assertIn("accounts", sa.inspect(c).get_table_names(schema="public"))
        finally:
            with self.admin.begin() as c:
                c.exec_driver_sql("DROP TABLE public.accounts")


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
