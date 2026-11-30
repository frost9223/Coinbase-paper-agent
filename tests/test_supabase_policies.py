"""Supabase portfolio access rules proven on a real PostgreSQL (roadmap step 3e).

Applies supabase/migrations/20261123002147_add_paper_portfolios.sql verbatim
to a throwaway database, with a minimal stand-in for Supabase's auth schema
(auth.users and an auth.uid() that reads request.jwt.claim.sub, as Supabase
does). Never touches a hosted database.
"""
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from psycopg import errors
from sqlalchemy.engine import make_url

MIGRATION = (Path(__file__).resolve().parents[1] / "supabase" / "migrations"
             / "20261123002147_add_paper_portfolios.sql")
USER_A = "00000000-0000-4000-8000-00000000000a"
USER_B = "00000000-0000-4000-8000-00000000000b"
AUTH_STAND_IN = """
create schema auth;
create table auth.users (id uuid primary key);
create function auth.uid() returns uuid language sql stable as
    $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
grant usage on schema auth to anon, authenticated;
grant execute on function auth.uid() to anon, authenticated;
"""


def libpq_url(value):
    url = make_url(value)
    assert url.host in ("localhost", "127.0.0.1"), "policy tests need a loopback PostgreSQL"
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


@unittest.skipUnless(os.getenv("NORTH_TEST_PG_URL"), "Requires disposable PostgreSQL fixture")
class SupabasePolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        admin_url = libpq_url(os.environ["NORTH_TEST_PG_URL"])
        cls.admin = psycopg.connect(admin_url, autocommit=True)
        can = cls.admin.execute(
            "select rolsuper or (rolcreatedb and rolcreaterole) from pg_roles where rolname = current_user"
        ).fetchone()[0]
        if not can:
            cls.admin.close()
            raise AssertionError("The PostgreSQL test role needs CREATEDB and CREATEROLE for the policy tests.")
        cls.database = "north_policy_" + uuid.uuid4().hex
        cls.admin.execute(f'create database "{cls.database}"')
        # Roles are cluster-wide. Create Supabase's two client roles only if this cluster lacks them,
        # and drop exactly those afterwards: tests/test_private_db.py requires that they don't exist.
        existing = {row[0] for row in cls.admin.execute(
            "select rolname from pg_roles where rolname in ('anon', 'authenticated')")}
        cls.created_roles = [role for role in ("anon", "authenticated") if role not in existing]
        for role in cls.created_roles:
            cls.admin.execute(f"create role {role} nologin")
        cls.url = make_url(admin_url).set(database=cls.database).render_as_string(hide_password=False)
        try:
            with psycopg.connect(cls.url, autocommit=True) as setup:
                setup.execute(AUTH_STAND_IN)
                setup.execute(MIGRATION.read_text())
                setup.execute("insert into auth.users (id) values (%s), (%s)", (USER_A, USER_B))
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.admin.execute(f'drop database if exists "{cls.database}" with (force)')
        for role in cls.created_roles:
            cls.admin.execute(f"drop role if exists {role}")
        cls.admin.close()

    def setUp(self):
        self.conn = psycopg.connect(self.url)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)

    def seed(self, user, portfolios='{"BTC-USD": {}}'):
        """Insert a row as the table owner, outside the client roles."""
        self.conn.execute("insert into public.paper_portfolios (user_id, portfolios) values (%s, %s)",
                          (user, portfolios))

    def as_user(self, user):
        self.conn.execute("set local role authenticated")
        self.conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (user,))

    def test_user_writes_and_reads_only_own_row(self):
        self.as_user(USER_A)
        self.conn.execute("insert into public.paper_portfolios (user_id, portfolios) values (%s, %s)",
                          (USER_A, '{"BTC-USD": {}}'))
        self.assertEqual(self.conn.execute("select user_id::text from public.paper_portfolios").fetchall(),
                         [(USER_A,)])
        self.conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (USER_B,))
        self.assertEqual(self.conn.execute("select count(*) from public.paper_portfolios").fetchone()[0], 0)

    def test_cannot_insert_for_someone_else(self):
        self.as_user(USER_A)
        with self.assertRaisesRegex(errors.InsufficientPrivilege, "row-level security"):
            self.conn.execute("insert into public.paper_portfolios (user_id, portfolios) values (%s, %s)",
                              (USER_B, '{"BTC-USD": {}}'))

    def test_cannot_update_someone_elses_row(self):
        self.seed(USER_B)
        self.as_user(USER_A)
        cursor = self.conn.execute("update public.paper_portfolios set portfolios = '{}' where user_id = %s",
                                   (USER_B,))
        self.assertEqual(cursor.rowcount, 0)

    def test_unfiltered_update_cannot_touch_someone_elses_row(self):
        # No WHERE clause, so no column is read and only the UPDATE policy applies: the SELECT
        # policy can't be what hides B's row here.
        self.seed(USER_B, '{"BTC-USD": {"owner": "B"}}')
        self.as_user(USER_A)
        cursor = self.conn.execute("""update public.paper_portfolios set portfolios = '{"BTC-USD": {"owner": "A"}}'""")
        self.assertEqual(cursor.rowcount, 0)
        self.conn.execute("reset role")
        stored = self.conn.execute("select portfolios from public.paper_portfolios where user_id = %s",
                                   (USER_B,)).fetchone()
        self.assertEqual(stored, ({"BTC-USD": {"owner": "B"}},))

    def test_user_id_cannot_change(self):
        self.seed(USER_A)
        self.as_user(USER_A)
        with self.assertRaises(errors.InsufficientPrivilege):
            self.conn.execute("update public.paper_portfolios set user_id = %s where user_id = %s",
                              (USER_B, USER_A))

    def test_anon_has_no_access(self):
        self.seed(USER_A)
        self.conn.execute("set local role anon")
        with self.assertRaises(errors.InsufficientPrivilege):
            self.conn.execute("select * from public.paper_portfolios")

    def test_delete_is_not_granted(self):
        self.seed(USER_A)
        self.as_user(USER_A)
        with self.assertRaises(errors.InsufficientPrivilege):
            self.conn.execute("delete from public.paper_portfolios where user_id = %s", (USER_A,))

    def test_unsupported_pair_is_rejected(self):
        self.as_user(USER_A)
        with self.assertRaises(errors.CheckViolation):
            self.conn.execute("insert into public.paper_portfolios (user_id, portfolios) values (%s, %s)",
                              (USER_A, '{"SOL-USD": {}}'))

    def test_stale_revision_save_changes_nothing(self):
        self.seed(USER_A, '{"BTC-USD": {"saved": "first"}}')
        self.as_user(USER_A)
        self.conn.execute("update public.paper_portfolios set revision = 2 where user_id = %s", (USER_A,))
        stale = self.conn.execute(
            "update public.paper_portfolios set portfolios = '{\"BTC-USD\": {\"saved\": \"stale\"}}', revision = 2 "
            "where user_id = %s and revision = 1", (USER_A,))
        self.assertEqual(stale.rowcount, 0)
        stored = self.conn.execute("select portfolios, revision from public.paper_portfolios").fetchone()
        self.assertEqual(stored, ({"BTC-USD": {"saved": "first"}}, 2))


if __name__ == "__main__":
    unittest.main()
