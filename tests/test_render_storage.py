"""Check the Render storage diagnostic offline, without printing connection details."""
import secrets
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import sqlalchemy as sa

from northsignal import private_db

ROOT = Path(__file__).resolve().parents[1]
REF = "abcdefghijklmnopqrst"
OTHER = REF[::-1]
PROJECT = f"https://{REF}.supabase.co"
DIRECT = sa.URL.create(
    "postgresql+psycopg", username="north_signal_app", password=secrets.token_hex(24),
    host=f"db.{REF}.supabase.co", database="postgres",
    query={"sslmode": "verify-full", "sslrootcert": "/fixture/ca.crt"},
)
POOL = DIRECT.set(host="aws-0-us-east-1.pooler.supabase.com", username=f"north_signal_app.{REF}")


class RenderStorageTests(unittest.TestCase):
    def check(self, expected, url=DIRECT, project=PROJECT, *, scoped=True):
        connect = Mock(side_effect=AssertionError("Connection attempt"))
        options = {"schema_translate_map": {None: private_db.SCHEMA}} if scoped else {}
        engine = sa.create_engine(url, creator=connect, hide_parameters=True, execution_options=options)
        self.addCleanup(engine.dispose)
        try:
            status = private_db.account_store_status(engine, project)
        except Exception:
            raise AssertionError("Storage classification raised an exception") from None
        self.assertFalse(connect.called)
        # Never include the returned value in a failure, even if it contains a URL.
        self.assertTrue(status == expected, f"Expected storage category {expected}")

    def test_local_and_unscoped_engines(self):
        self.check("sqlite", sa.URL.create("sqlite", database=":memory:"), scoped=False)
        self.check("unscoped", scoped=False)

    def test_direct_and_session_pooler_references(self):
        for url in (DIRECT, POOL):
            self.check("same-project", url)
            self.check("same-project", url.set(port=5432))
        self.check("different-project", DIRECT.set(host=f"db.{OTHER}.supabase.co"))
        self.check("different-project", POOL.set(username=f"north_signal_app.{OTHER}"))

    def test_invalid_public_project(self):
        for index, project in enumerate((
            "", "https://short.supabase.co", PROJECT.replace("https:", "http:"),
            PROJECT + ".invalid", PROJECT + "/path", PROJECT + "?query", PROJECT + "#fragment",
            PROJECT.replace("://", "://user@"), PROJECT + ":garbage",
        )):
            with self.subTest(case=index):
                self.check("unverified", project=project)

    def test_unrecognized_or_unsafe_database_settings(self):
        for index, url in enumerate((
            DIRECT.set(host="db.example.invalid"), DIRECT.set(host=DIRECT.host + ".invalid"),
            DIRECT.set(host="db.short.supabase.co"), DIRECT.set(username=POOL.username),
            DIRECT.set(username="north_signal_migrator"), DIRECT.set(database="other"),
            DIRECT.set(query={"sslmode": "verify-full"}),
            DIRECT.update_query_dict({"sslmode": "require"}),
            DIRECT.update_query_dict({"host": "other.invalid"}),
            POOL.set(username=DIRECT.username), POOL.set(username=POOL.username + ".extra"),
            POOL.set(host=POOL.host + ".invalid"), POOL.set(port=6543),
        )):
            with self.subTest(case=index):
                self.check("unverified", url)

    def test_only_render_web_boot_emits_one_redacted_line(self):
        # Stop the child even if startup catches connection exceptions. libpq
        # bypasses Python socket hooks, so block the database driver as well.
        boot = """
import os, sys
sys.path.insert(0, sys.argv[1])
def deny(*args, **kwargs):
    os._exit(42)
def audit(event, args):
    if event in ("socket.getaddrinfo", "socket.connect", "socket.sendto"):
        deny()
sys.addaudithook(audit)
import psycopg
psycopg.connect = deny
import web
"""
        for kind, settings, expected in (
            ("web", {"RENDER": "true", "RENDER_SERVICE_TYPE": "web"}, [b"Account storage check: same-project"]),
            ("worker", {"RENDER": "true", "RENDER_SERVICE_TYPE": "worker"}, []),
            ("local", {}, []),
        ):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                env = dict(HOME=tmp, TMPDIR=tmp, NORTH_DB_SCHEMA=private_db.SCHEMA,
                           DATABASE_URL=DIRECT.render_as_string(hide_password=False),
                           SUPABASE_URL=PROJECT, **settings)
                result = subprocess.run(
                    [sys.executable, "-IB", "-c", boot, str(ROOT)], cwd=tmp, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20,
                )
                self.assertEqual(result.returncode, 0)
                self.assertTrue(result.stdout.splitlines() == expected, "Unexpected startup output")
