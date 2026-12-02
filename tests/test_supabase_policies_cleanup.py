"""The Supabase policy tests must leave the shared test cluster as they found it."""
import os
import unittest

import psycopg

import test_supabase_intake_policies as intake_policies
import test_supabase_policies as policies


@unittest.skipUnless(os.getenv("NORTH_TEST_PG_URL"), "Requires disposable PostgreSQL fixture")
class PolicyTestCleanup(unittest.TestCase):
    def test_policy_suite_leaves_no_roles_or_databases_behind(self):
        url = policies.libpq_url(os.environ["NORTH_TEST_PG_URL"])
        with psycopg.connect(url, autocommit=True) as conn:
            before = conn.execute("select rolname from pg_roles where rolname in ('anon', 'authenticated')").fetchall()
            self.assertEqual(before, [], "anon/authenticated already exist; the private DB suite would fail")
            suites = unittest.TestSuite(
                unittest.defaultTestLoader.loadTestsFromTestCase(case)
                for case in (policies.SupabasePolicyTests, intake_policies.IntakePolicyTests)
            )
            result = unittest.TextTestRunner(verbosity=0).run(suites)
            self.assertTrue(result.wasSuccessful())
            roles = conn.execute("select rolname from pg_roles where rolname in ('anon', 'authenticated')").fetchall()
            databases = conn.execute("select datname from pg_database where datname like 'north_policy_%'").fetchall()
        self.assertEqual((roles, databases), ([], []))


if __name__ == "__main__":
    unittest.main()
