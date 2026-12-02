"""Waitlist and feedback access rules proven on a real PostgreSQL.

Applies supabase/migrations/20261201235000_add_waitlist_and_feedback.sql verbatim to a
throwaway database that has Supabase's two client roles. The publishable key acts as
the anon role, so every check runs as anon. Never touches a hosted database.
"""
import os
import unittest
import uuid
from pathlib import Path

import psycopg
from psycopg import errors
from sqlalchemy.engine import make_url

from test_supabase_policies import libpq_url

MIGRATION = (Path(__file__).resolve().parents[1] / "supabase" / "migrations"
             / "20261201235000_add_waitlist_and_feedback.sql")
WAITLIST = "insert into public.waitlist (email, plan, source) values (%s, %s, %s)"
FEEDBACK = "insert into public.feedback (page, rating, message, email) values (%s, %s, %s, %s)"


@unittest.skipUnless(os.getenv("NORTH_TEST_PG_URL"), "Requires disposable PostgreSQL fixture")
class IntakePolicyTests(unittest.TestCase):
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
        # Same rule as test_supabase_policies.py: create the client roles only if missing, and
        # drop exactly those afterwards, because tests/test_private_db.py needs them absent.
        existing = {row[0] for row in cls.admin.execute(
            "select rolname from pg_roles where rolname in ('anon', 'authenticated')")}
        cls.created_roles = [role for role in ("anon", "authenticated") if role not in existing]
        for role in cls.created_roles:
            cls.admin.execute(f"create role {role} nologin")
        cls.url = make_url(admin_url).set(database=cls.database).render_as_string(hide_password=False)
        try:
            with psycopg.connect(cls.url, autocommit=True) as setup:
                setup.execute("grant usage on schema public to anon, authenticated")
                setup.execute(MIGRATION.read_text())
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

    def as_anon(self):
        self.conn.execute("set local role anon")

    def refused(self, error, sql, params=()):
        with self.assertRaises(error) as caught:
            with self.conn.transaction():
                self.conn.execute(sql, params)
        return caught.exception

    def owner_count(self, table):
        self.conn.execute("reset role")
        return self.conn.execute(f"select count(*) from public.{table}").fetchone()[0]

    def test_anon_can_join_the_waitlist_but_not_read_it(self):
        self.as_anon()
        self.conn.execute(WAITLIST, ("tester@example.com", "premium", "home"))
        self.refused(errors.InsufficientPrivilege, "select email from public.waitlist")
        self.assertEqual(self.owner_count("waitlist"), 1)

    def test_anon_can_send_feedback_but_not_read_it(self):
        self.as_anon()
        self.conn.execute(FEEDBACK, ("paper", None, "The buy button was easy to find.", None))
        self.conn.execute(FEEDBACK, ("other", 5, "Great", "tester@example.com"))
        self.refused(errors.InsufficientPrivilege, "select message from public.feedback")
        self.assertEqual(self.owner_count("feedback"), 2)

    def test_anon_cannot_change_or_delete_rows(self):
        self.conn.execute(WAITLIST, ("owner-seeded@example.com", "free", "pricing"))
        self.conn.execute(FEEDBACK, ("home", 3, "Seeded by the owner", None))
        self.as_anon()
        for sql in ("update public.waitlist set plan = 'premium'", "delete from public.waitlist",
                    "update public.feedback set message = 'changed'", "delete from public.feedback",
                    "truncate public.waitlist"):
            with self.subTest(sql=sql):
                self.refused(errors.InsufficientPrivilege, sql)
        self.assertEqual(self.owner_count("waitlist"), 1)

    def test_anon_cannot_choose_the_id_or_time(self):
        self.as_anon()
        self.refused(errors.InsufficientPrivilege,
                     "insert into public.waitlist (email, created_at) values ('a@example.com', now())")
        self.refused(errors.InsufficientPrivilege,
                     "insert into public.feedback (message, created_at) values ('hi', now())")

    def test_a_repeat_email_is_refused(self):
        self.as_anon()
        self.conn.execute(WAITLIST, ("tester@example.com", "unsure", "home"))
        self.refused(errors.UniqueViolation, WAITLIST, ("tester@example.com", "free", "pricing"))

    def test_waitlist_values_outside_the_form_are_refused(self):
        self.as_anon()
        for row in (("Tester@Example.com", "free", "home"), ("no-at-sign.example.com", "free", "home"),
                    ("two words@example.com", "free", "home"), ("tester@example", "free", "home"),
                    ("x" * 250 + "@a.co", "free", "home"),
                    ("tester@example.com", "vip", "home"), ("tester@example.com", "free", "elsewhere")):
            with self.subTest(row=row):
                self.refused(errors.CheckViolation, WAITLIST, row)

    def test_feedback_values_outside_the_form_are_refused(self):
        self.as_anon()
        for row in (("paper", 0, "hi", None), ("paper", 6, "hi", None), ("paper", None, "", None),
                    ("paper", None, "   \n ", None), ("paper", None, "x" * 2001, None),
                    ("admin", None, "hi", None), ("paper", None, "hi", "Tester@Example.com")):
            with self.subTest(row=row[:2] + (row[2][:10],) + row[3:]):
                self.refused(errors.CheckViolation, FEEDBACK, row)
        self.conn.execute(FEEDBACK, ("paper", None, "x" * 2000, None))

    def test_the_guard_stops_the_21st_row_in_a_minute(self):
        self.as_anon()
        for number in range(20):
            self.conn.execute(WAITLIST, (f"tester{number}@example.com", "unsure", "home"))
        stopped = self.refused(psycopg.Error, WAITLIST, ("tester20@example.com", "unsure", "home"))
        self.assertEqual(stopped.sqlstate, "PT429")
        # Each table has its own count.
        self.conn.execute(FEEDBACK, ("paper", 4, "Still accepted", None))

    def test_rows_older_than_a_minute_do_not_count(self):
        self.conn.execute(
            "insert into public.feedback (message, created_at) "
            "select 'earlier', now() - interval '2 minutes' from generate_series(1, 25)")
        self.as_anon()
        self.conn.execute(FEEDBACK, ("paper", 2, "Accepted after older rows", None))


if __name__ == "__main__":
    unittest.main()
