"""Exercise synthetic waitlist and feedback records on the recovery runner's private sockets."""
from pathlib import Path

import psycopg

MIGRATION = (Path(__file__).resolve().parents[2] / "supabase/migrations"
             / "20261201235000_add_waitlist_and_feedback.sql")
ROLES = ("anon", "authenticated")
FORM_COLUMNS = {
    "waitlist": ["email", "plan", "source"],
    "feedback": ["page", "rating", "message", "email"],
}


def _snapshot(conn):
    rows = {table: conn.execute(f"SELECT * FROM public.{table} ORDER BY id").fetchall()
            for table in FORM_COLUMNS}
    sequences = {table: conn.execute(f"SELECT last_value, is_called FROM public.{table}_id_seq").fetchone()
                 for table in FORM_COLUMNS}
    return rows, sequences


def seed_intake(cluster):
    cluster.fixture(MIGRATION.read_text())
    with cluster.connect(autocommit=True) as conn:
        for role in ROLES:
            with conn.transaction():
                conn.execute(f"SET LOCAL ROLE {role}")
                email = f"{role}@example.invalid"
                conn.execute("INSERT INTO public.waitlist (email, plan, source) VALUES (%s, 'free', 'pricing')",
                             (email,))
                conn.execute("""
                    INSERT INTO public.feedback (page, rating, message, email) VALUES
                    ('paper', NULL, 'Synthetic anonymous report', NULL),
                    ('analytics', 4, 'Synthetic report with contact', %s)
                """, (email,))
        # Leave a gap so resetting each identity to max(id) would fail the restore check.
        for table in FORM_COLUMNS:
            conn.execute(f"SELECT nextval('public.{table}_id_seq')")
        rows, sequences = _snapshot(conn)
        assert len(rows["waitlist"]) == 2 and len(rows["feedback"]) == 4
        for table in FORM_COLUMNS:
            assert sequences[table] == (rows[table][-1][0] + 1, True)
        return rows, sequences


def _refused(conn, statement, state="42501", params=()):
    try:
        with conn.transaction():
            conn.execute(statement, params)
    except psycopg.Error as exc:
        assert exc.sqlstate == state, f"Expected SQLSTATE {state}, got {exc.sqlstate}"
    else:
        raise AssertionError(f"Expected SQLSTATE {state}")


def _check_client(conn, table, role, last_value):
    with conn.transaction(force_rollback=True):
        # Ordinary nextval calls survive rollback. A transactional restart at the
        # verified next ID keeps even the identity probes out of the next dump.
        sequence = f"public.{table}_id_seq"
        conn.execute(f"ALTER SEQUENCE {sequence} RESTART WITH {last_value + 1}")
        # now() stays fixed for the transaction, including the guard's count.
        recent, = conn.execute(f"""SELECT count(*) FROM public.{table}
                                   WHERE created_at > now() - interval '1 minute'""").fetchone()
        conn.execute(f"SET LOCAL ROLE {role}")
        access = conn.execute("""
            SELECT row_security_active(oid),
                   has_table_privilege(oid, 'INSERT, DELETE, TRUNCATE, TRIGGER, MAINTAIN'),
                   has_any_column_privilege(oid, 'SELECT, UPDATE, REFERENCES'),
                   ARRAY(SELECT attname::text FROM pg_attribute
                         WHERE attrelid = c.oid AND attnum > 0 AND NOT attisdropped
                           AND has_column_privilege(attrelid, attnum, 'INSERT') ORDER BY attnum)
            FROM pg_class c WHERE oid = %s::regclass
        """, (f"public.{table}",)).fetchone()
        assert access == (True, False, False, FORM_COLUMNS[table]), f"Unexpected {role} access to {table}"
        _refused(conn, f"SELECT * FROM public.{table}")
        _refused(conn, f"UPDATE public.{table} SET email = NULL WHERE false")
        _refused(conn, f"DELETE FROM public.{table} WHERE false")

        field = "email" if table == "waitlist" else "message"
        insert = f"INSERT INTO public.{table} ({field}) VALUES (%s)"
        for number in range(recent, 20):
            assert conn.execute(insert, (f"probe{number}@example.invalid",)).rowcount == 1
        _refused(conn, insert, "PT429", ("probe20@example.invalid",))


def verify_intake(cluster, expected):
    with cluster.connect(autocommit=True) as conn:
        assert _snapshot(conn) == expected, "Restore changed intake records or sequences"
        _, sequences = expected
        for table, (last_value, _) in sequences.items():
            for role in ROLES:
                _check_client(conn, table, role, last_value)
        assert _snapshot(conn) == expected, "Client checks changed intake records or sequences"
