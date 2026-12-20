"""Exercise synthetic waitlist and feedback records on the recovery runner's private sockets."""
from datetime import timedelta
from heapq import nlargest
from pathlib import Path
from time import sleep

import psycopg

MIGRATION = (Path(__file__).resolve().parents[2] / "supabase/migrations"
             / "20261201235000_add_waitlist_and_feedback.sql")
ROLES = ("anon", "authenticated")
FORM_COLUMNS = {
    "waitlist": ["email", "plan", "source"],
    "feedback": ["page", "rating", "message", "email"],
}
LIMIT = 20
WINDOW = timedelta(minutes=1)


def _snapshot(conn):
    rows = {}
    for table in FORM_COLUMNS:
        result = conn.execute(f"SELECT * FROM public.{table} ORDER BY id")
        assert [column.name for column in result.description[:2]] == ["id", "created_at"]
        rows[table] = result.fetchall()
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


def seed_large_batch(cluster):
    """Retain the restored form entries and put a full minute ahead of older rows."""
    with cluster.connect() as conn:
        for table, field in (("waitlist", "email"), ("feedback", "message")):
            total, recent = conn.execute(f"""
                SELECT count(*), count(*) FILTER (WHERE created_at > now() - interval '1 minute')
                FROM public.{table}
            """).fetchone()
            fresh = LIMIT - recent
            assert 0 < fresh <= LIMIT and total + fresh < 256
            # Add history before filling the window. Give one row a head start
            # so the rehearsal need not spend an entire minute waiting.
            conn.execute(f"""
                INSERT INTO public.{table} ({field}, created_at)
                SELECT 'past-' || n || '@example.invalid', now() - interval '1 day'
                FROM generate_series(1, %s) AS n
            """, (256 - total - fresh,))
            conn.execute(f"""
                INSERT INTO public.{table} ({field}, created_at)
                SELECT 'new-' || n || '@example.invalid',
                       CASE WHEN n=1 THEN now() - interval '40 seconds' ELSE now() END
                FROM generate_series(1, %s) AS n
            """, (fresh,))
            # pg_dump need not return rows chronologically. Force the adverse
            # layout in this disposable source only, without changing any date.
            conn.execute(f"CREATE INDEX {table}_newest ON public.{table} (created_at DESC, id)")
            conn.execute(f"CLUSTER public.{table} USING {table}_newest")
            first, = conn.execute(f"""
                SELECT count(*) FROM (SELECT created_at FROM public.{table} ORDER BY ctid LIMIT 20) head
                WHERE created_at > now() - interval '1 minute'
            """).fetchone()
            assert first == LIMIT
            conn.execute(f"SELECT nextval('public.{table}_id_seq')")
        rows, sequences = _snapshot(conn)
        for table in FORM_COLUMNS:
            assert len(rows[table]) == 256 and sequences[table] == (rows[table][-1][0] + 1, True)
        return rows, sequences


def wait_for_intake_window(target, expected):
    """Wait at most one minute on an empty, isolated restore with writers stopped."""
    rows, _ = expected
    # The guard checks the rows already copied, even before a historical row.
    # With <=20 total, no 21st insert exists. Otherwise the 20th newest
    # timestamp in each table must have aged out before COPY can be order-safe.
    cutoffs = []
    for table in FORM_COLUMNS:
        if len(rows[table]) > LIMIT:
            dates = (row[1] for row in rows[table])  # id, created_at, form fields
            cutoffs.append(nlargest(LIMIT, dates)[-1] + WINDOW)
    if not cutoffs:
        return
    cutoff = max(cutoffs)
    with target.connect(autocommit=True) as conn:
        def remaining():
            return cutoff - conn.execute("SELECT clock_timestamp()").fetchone()[0]
        delay = remaining()
        if delay > WINDOW:
            raise RuntimeError("Intake replay exceeds one minute. Check fixture timestamps and clocks.")
        if delay.total_seconds() > 0:
            sleep(delay.total_seconds())
            if remaining().total_seconds() > 0:
                raise RuntimeError("Intake window still full. Public restore stopped before COPY.")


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
        for number in range(recent, LIMIT):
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
