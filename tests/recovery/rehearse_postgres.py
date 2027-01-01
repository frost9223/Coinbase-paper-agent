#!/usr/bin/env python3
"""Restore synthetic PG17 data before and after the private invitation upgrade.

No input DSNs, production data, TCP listeners, hosted credentials or artifacts.
The source uses the portfolio and intake migrations with a minimal Auth mock.
The private account schema is built by the application migrations.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from contextlib import ExitStack

import psycopg

from check_encryption import round_trip
from intake import MIGRATION as INTAKE_MIGRATION
from intake import seed_intake, seed_large_batch, verify_intake, wait_for_intake_window
from flask_accounts import (
    account_snapshot, finish_pending_invitation, seed_accounts, seed_invitations, upgrade_restored,
    verify_accounts, verify_administrator_grant_drift,
)

HERE = Path(__file__).resolve().parent
PRIVATE_PERMISSIONS = (HERE / "private_permissions.sql").read_text()
PORTFOLIO_MIGRATION = HERE.parents[1] / "supabase/migrations/20261123002147_add_paper_portfolios.sql"
PUBLIC_TABLES = ("paper_portfolios", "waitlist", "feedback")
PUBLIC_SEQUENCES = ("waitlist_id_seq", "feedback_id_seq")
OWNER1 = "00000000-0000-4000-8000-000000000001"
OWNER2 = "00000000-0000-4000-8000-000000000002"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class Cluster:
    def __init__(self, root, bindir):
        root.mkdir(mode=0o700)
        self.root, self.bin = root, bindir
        self.data, self.sock = root / "data", root / "socket"
        self.sock.mkdir(mode=0o700)
        self.env = {"PATH": str(bindir) + ":/usr/bin:/bin", "HOME": str(root),
                    "LANG": "C", "PGPASSFILE": "/dev/null"}

    def run(self, tool, *args, check=True):
        return subprocess.run([str(self.bin / tool), *map(str, args)],
                              env=self.env, text=True, capture_output=True,
                              check=check, timeout=90)

    def start(self):
        self.run("initdb", "-D", self.data, "-U", "rehearsal_admin",
                 "--encoding=UTF8", "--auth-local=trust", "--auth-host=reject", "--no-instructions")
        self.run("pg_ctl", "-D", self.data, "-l", self.root / "pg.log",
                 "-o", f"-c listen_addresses='' -c unix_socket_directories='{self.sock}' "
                       "-c unix_socket_permissions=0700 -p 55432", "-w", "start")
        require(self.sql("SHOW server_version_num;").startswith("17"),
                "PostgreSQL 17 required")
        require(self.sql("SHOW listen_addresses;") == "", "TCP must be disabled")
        self.sql("CREATE DATABASE fixture;")
        self.sql("CREATE ROLE anon LOGIN; CREATE ROLE authenticated LOGIN; "
                 "CREATE ROLE service_role NOLOGIN;")

    def stop(self):
        if (self.data / "postmaster.pid").exists():
            self.run("pg_ctl", "-D", self.data, "-m", "fast", "-w", "stop")

    def client(self, tool, *args, user="rehearsal_admin", **kwargs):
        return self.run(tool, "-h", self.sock, "-p", "55432", "-U", user, *args, **kwargs)

    def sql(self, statement, user="rehearsal_admin", db="postgres"):
        return self.client("psql", "-X", "-d", db, "-v", "ON_ERROR_STOP=1",
                           "-qAt", "-c", statement, user=user).stdout.strip()

    def denied(self, statement, user):
        result = self.client("psql", "-X", "-d", "fixture", "-v", "ON_ERROR_STOP=1",
                             "-qAt", "-c", statement, user=user, check=False)
        require(result.returncode == 1 and "permission denied" in result.stderr.lower(),
                "Expected PostgreSQL permission denial")

    def fixture(self, statement, user="rehearsal_admin"):
        return self.sql(statement, user, db="fixture")

    def connect(self, *, autocommit=False):
        return psycopg.connect(host=str(self.sock), port=55432, dbname="fixture",
                               user="rehearsal_admin", autocommit=autocommit)


def prepare_project_admin(cluster):
    cluster.fixture("CREATE ROLE postgres LOGIN CREATEROLE NOSUPERUSER NOINHERIT")
    cluster.fixture("GRANT CREATE ON DATABASE fixture TO postgres")


def verify_creator_memberships(cluster):
    rows = cluster.fixture("""
        SELECT roleid::regrole::text FROM pg_auth_members
        WHERE member = 'postgres'::regrole AND admin_option
          AND NOT set_option AND NOT inherit_option
          AND roleid IN ('north_signal_app'::regrole, 'north_signal_migrator'::regrole)
        ORDER BY 1
    """)
    require(rows.splitlines() == ["north_signal_app", "north_signal_migrator"],
            "Expected managed administrator memberships")


def seed(source):
    source.fixture("""
        CREATE SCHEMA auth;
        CREATE TABLE auth.users (id uuid PRIMARY KEY);
        CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
            SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
        $$;
        GRANT USAGE ON SCHEMA auth TO authenticated;
    """)
    source.fixture(PORTFOLIO_MIGRATION.read_text())
    prepare_project_admin(source)
    source.fixture((HERE / "provisioning.PROPOSAL.sql").read_text(), "postgres")
    verify_creator_memberships(source)
    source.fixture("ALTER ROLE north_signal_migrator LOGIN")
    seed_accounts(source)
    source.fixture("ALTER ROLE north_signal_app LOGIN")
    source.fixture(f"""
        INSERT INTO auth.users VALUES ('{OWNER1}'), ('{OWNER2}');
        INSERT INTO public.paper_portfolios (user_id,portfolios,revision) VALUES
          ('{OWNER1}', '{{"BTC-USD":{{"balance":123}}}}', 3),
          ('{OWNER2}', '{{"ETH-USD":{{"balance":456}}}}', 5);
    """)


def portfolio_check(product, balance):
    # Compare the whole JSONB value without exposing the portfolio. No WHERE
    # clause: the authenticated role must see exactly one row through RLS.
    return (f"SELECT user_id, portfolios = jsonb_build_object('{product}', "
            f"jsonb_build_object('balance', {balance})), revision FROM public.paper_portfolios;")


def verify_portfolio_drift(cluster):
    """A text-only balance comparison would accept all three changes."""
    for replacement in (
        '{"BTC-USD":{"balance":"123"}}',
        '{"BTC-USD":{"balance":123,"extra":true}}',
        '{"BTC-USD":{"balance":123},"ETH-USD":{"balance":456}}',
    ):
        result = cluster.fixture(
            f"BEGIN; SET LOCAL request.jwt.claim.sub = '{OWNER1}'; "
            f"UPDATE public.paper_portfolios SET portfolios = '{replacement}' WHERE user_id = '{OWNER1}'; "
            + portfolio_check("BTC-USD", 123) + " ROLLBACK;", "authenticated")
        require(result == f"{OWNER1}|f|3", "Portfolio drift went undetected")
    verify_portfolios(cluster)
    print("PASS: rejected a string balance, an extra field and an unexpected holding")


def verify_portfolios(cluster):
    require(cluster.fixture("SELECT count(*) FROM auth.users;") == "2", "Auth fixture count")
    require(cluster.fixture("SELECT count(*) FROM public.paper_portfolios;") == "2",
            "Portfolio fixture count")
    for owner, product, balance, revision in (
        (OWNER1, "BTC-USD", 123, 3), (OWNER2, "ETH-USD", 456, 5),
    ):
        result = cluster.fixture(
            f"SET request.jwt.claim.sub = '{owner}'; "
            + portfolio_check(product, balance), "authenticated")
        require(result == f"{owner}|t|{revision}", "Owner isolation or data mismatch")
    require(cluster.fixture(
        "SELECT count(*) FROM pg_policies WHERE schemaname='public' "
        "AND tablename='paper_portfolios';") == "3", "Portfolio policies missing")
    require(cluster.fixture(
        "SELECT relrowsecurity FROM pg_class WHERE oid='public.paper_portfolios'::regclass;")
        == "t", "Portfolio RLS disabled")
    cluster.denied("SELECT * FROM public.paper_portfolios;", "anon")
    cluster.denied("SELECT * FROM north_signal.accounts;", "authenticated")
    cluster.denied("CREATE TABLE north_signal.nope(id int);", "north_signal_app")


def verify(cluster, invitation_rows):
    verify_accounts(cluster, invitation_rows)
    verify_portfolios(cluster)
    require(cluster.fixture(
        "SELECT count(*) FROM pg_policies WHERE schemaname='north_signal' "
        "AND policyname='north_signal_backend';") == "6", "Private policies missing")
    cluster.denied("SELECT * FROM north_signal.beta_invitations;", "authenticated")
    cluster.denied("DELETE FROM north_signal.beta_invitations WHERE false;", "north_signal_app")


def verify_private_permissions(cluster, expected_tables):
    with cluster.connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        result = conn.execute(PRIVATE_PERMISSIONS).fetchone()
        require(result == (expected_tables, 0, 0), "Check private table count, default grants and MAINTAIN")


def verify_permission_drift(cluster):
    """Prove the catalog check catches drift in disposable transactions only."""
    probes = (
        ("ALTER DEFAULT PRIVILEGES FOR ROLE north_signal_migrator GRANT SELECT ON TABLES TO PUBLIC",
         (7, 1, 0)),
        ("ALTER DEFAULT PRIVILEGES FOR ROLE north_signal_migrator IN SCHEMA north_signal "
         "GRANT INSERT ON TABLES TO authenticated", (7, 1, 0)),
        ("GRANT MAINTAIN ON north_signal.accounts TO north_signal_app", (7, 0, 1)),
        ("GRANT MAINTAIN ON north_signal.beta_invitations TO PUBLIC", (7, 0, 4)),
    )
    with cluster.connect(autocommit=True) as conn:
        for statement, expected in probes:
            with conn.transaction(force_rollback=True):
                conn.execute(statement)
                require(conn.execute(PRIVATE_PERMISSIONS).fetchone() == expected,
                        "Private permission drift went undetected")
    verify_private_permissions(cluster, 7)
    print("PASS: detected global and schema defaults, direct and public MAINTAIN grants")


def verify_public_archive(source, dump):
    """Check the actual archive before encryption, independent of restore filters."""
    listing = source.run("pg_restore", "--list", dump).stdout
    # Ignore the dump ID, catalog OIDs and owner. Reject extra or duplicate entries.
    entries = [" ".join(line.split()[3:-1]) for line in listing.splitlines()
               if line.strip() and not line.startswith(";")]
    expected = [f"TABLE DATA public {table}" for table in PUBLIC_TABLES]
    expected.extend(f"SEQUENCE SET public {seq}" for seq in PUBLIC_SEQUENCES)
    require(sorted(entries) == sorted(expected), "Unexpected public archive contents")


def encrypted_archives(source):
    """Share a snapshot across the archives. Keep writers idle for sequence state."""
    # Model another application using the same schema on each source cluster.
    source.fixture("""
        CREATE TABLE public.unrelated (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY);
        INSERT INTO public.unrelated DEFAULT VALUES;
    """)
    dumps = {}
    with source.connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot = conn.execute("SELECT pg_export_snapshot()").fetchone()[0]
        # Auth here is only the two synthetic user IDs and uid() used by the portfolio fixture.
        for schema in ("north_signal", "auth", "public"):
            directory = source.root / schema
            directory.mkdir(mode=0o700)
            dumps[schema] = directory / "fixture.dump"
            selection = ["--schema", schema]
            if schema == "public":
                selection = ["--data-only", "--no-large-objects"]
                selection.extend(f"--table=public.{name}" for name in PUBLIC_TABLES + PUBLIC_SEQUENCES)
            source.client("pg_dump", "-Fc", "--strict-names", *selection,
                          "--snapshot", snapshot, "-f", dumps[schema], "fixture")
            if schema == "public":
                verify_public_archive(source, dumps[schema])
    return {schema: round_trip(dump, dump.parent) for schema, dump in dumps.items()}


def restore_into(source, target, intake_rows, *, private_tables):
    verify_private_permissions(source, private_tables)
    archives = encrypted_archives(source)
    print("PASS: verified three encrypted copies and refused each truncated copy before decryption")
    print("PASS: AES-256 and SHA-256 for separate account, mock Auth and public archives")
    source.stop()
    target.start()
    # Logical archives exclude global roles. Recreate only the fixture roles.
    prepare_project_admin(target)
    target.fixture("""
        CREATE ROLE north_signal_migrator NOLOGIN NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
        CREATE ROLE north_signal_app LOGIN NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    """, "postgres")
    verify_creator_memberships(target)

    def restore(schema):
        target.client("pg_restore", "--exit-on-error", "--single-transaction",
                      "-d", "fixture", archives[schema])

    restore("north_signal")
    require(target.fixture("""
        SELECT to_regclass('north_signal.accounts') IS NOT NULL
           AND to_regnamespace('auth') IS NULL
           AND NOT EXISTS (SELECT FROM pg_class WHERE relnamespace = 'public'::regnamespace)
    """) == "t", "Private archive must restore independently of mock Auth and public data")
    restore("auth")
    require(target.fixture("SELECT count(*) FROM auth.users") == "2", "Mock Auth restore failed")
    # Rebuild foreign keys, policies, grants and intake triggers from reviewed SQL.
    target.fixture(PORTFOLIO_MIGRATION.read_text())
    target.fixture(INTAKE_MIGRATION.read_text())
    wait_for_intake_window(target, intake_rows)
    restore("public")
    require(target.fixture("""
        SELECT to_regclass('public.unrelated') IS NULL
           AND to_regclass('public.unrelated_id_seq') IS NULL
    """) == "t", "Unrelated public objects were restored")
    print("PASS: public archive contained only three application tables and two identity sequences")
    verify_private_permissions(target, private_tables)
    verify_portfolios(target)
    verify_intake(target, intake_rows)
    print("PASS: isolated private restore, portfolio ownership and protected waitlist and feedback")


def main():
    require(__debug__, "Account checks require Python assertions")
    require(os.geteuid() != 0, "Must run as an unprivileged OS user")
    require(len(__import__("sys").argv) == 1, "No arguments or database URLs accepted")
    initdb = shutil.which("initdb")
    if initdb:
        bindir = Path(initdb).parent
    else:
        config = shutil.which("pg_config")
        require(bool(config), "PostgreSQL tools unavailable")
        bindir = Path(subprocess.check_output([config, "--bindir"], text=True).strip())
    for tool in ("initdb", "pg_ctl", "psql", "pg_dump", "pg_restore"):
        require((bindir / tool).is_file(), f"Missing PostgreSQL tool: {tool}")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="ns-recovery-") as temp:
        root = Path(temp)
        with ExitStack() as cleanup:
            previous = Cluster(root / "previous", bindir)
            source = Cluster(root / "upgraded", bindir)
            target = Cluster(root / "restored", bindir)
            for cluster in (previous, source, target):
                cleanup.callback(cluster.stop)
            previous.start()
            seed(previous)
            intake_rows = seed_intake(previous)
            verify_intake(previous, intake_rows)
            verify_portfolios(previous)
            original = account_snapshot(previous, before_upgrade=True)
            restore_into(previous, source, intake_rows, private_tables=6)
            upgrade_restored(source, original)
            verify_administrator_grant_drift(source)
            verify_permission_drift(source)
            verify_portfolio_drift(source)
            invitation_rows, pending_code = seed_invitations(source)
            verify(source, invitation_rows)
            intake_rows = seed_large_batch(source)
            verify_intake(source, intake_rows)
            # Sign-in changes quota counters. Compare the copies before signing in again.
            current = account_snapshot(source, before_upgrade=False)
            restore_into(source, target, intake_rows, private_tables=7)
            print("PASS: 256 waitlist and 256 feedback rows, newest first, with both intake guards active")
            require(account_snapshot(target, before_upgrade=False) == current,
                    "Second restore changed private records")
            print("PASS: second restore preserved every field in all six private application tables")
            verify(target, invitation_rows)
            finish_pending_invitation(target, pending_code)
            print("PASS: active and revoked grants, restored local verification mail, "
                  "single-use invitation, sample pause and same-session revocation")
            print("PASS: independent PostgreSQL 17 restoration, portfolio ownership, "
                  "RLS, restricted access and runtime DDL denial")
    print("PASS: disposable clusters and temporary backup files cleaned up")


if __name__ == "__main__":
    main()
