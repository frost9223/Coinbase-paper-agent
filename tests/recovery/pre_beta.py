"""Build and exercise the previous private layout on disposable PostgreSQL."""
from unittest.mock import patch

import sqlalchemy as sa

from northsignal import private_db
from northsignal.db import accounts, identity_links, account_mail, usage, events, migrate

PREVIOUS = "0003_identity_links"
CURRENT = "0004_beta_invitations"
REVISION = sa.text("SELECT version_num FROM north_signal.alembic_version")


def previous_engine(url):
    return sa.create_engine(url, hide_parameters=True,
                            connect_args={"options": "-c search_path=north_signal,pg_temp"})


def create_previous_schema(owner):
    # Private upgrades always target head. Recreate the old grants only in this fixture.
    migrate(owner, PREVIOUS)
    with owner.begin() as conn:
        names = set(sa.inspect(conn).get_table_names(schema=private_db.SCHEMA))
        assert names == private_db.PRE_BETA_TABLES
        conn.exec_driver_sql("GRANT USAGE ON SCHEMA north_signal TO north_signal_app")
        for table in sorted(names):
            conn.exec_driver_sql(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            if table != "alembic_version":
                conn.exec_driver_sql(f"CREATE POLICY north_signal_backend ON {table} "
                                     "TO north_signal_app USING (true) WITH CHECK (true)")
                conn.exec_driver_sql(f"GRANT {private_db.GRANTS[table]} ON {table} TO north_signal_app")


def snapshot(runtime, *, before_upgrade):
    """Compare every original column in memory. Never print or persist the rows."""
    with runtime.connect() as conn:
        layout = private_db.schema_check(conn, allow_pre_beta=before_upgrade)
        assert layout == (private_db.PRE_BETA_TABLES if before_upgrade else private_db.TABLES)
        private_db.verify_grants(conn, expected=layout)
        return {
            table.name: conn.execute(sa.select(table).order_by(*table.primary_key.columns)).all()
            for table in (accounts, identity_links, account_mail, usage, events)
        }


def fail_upgrade(owner):
    """Abort after the real upgrade and grant audit, immediately before commit."""
    class InjectedFailure(Exception):
        pass

    secure = private_db.secure_migration

    def abort_after_upgrade(conn):
        secure(conn)
        assert conn.execute(REVISION).scalar_one() == CURRENT
        conn.exec_driver_sql("UPDATE north_signal.accounts SET session_version = session_version + 1")
        conn.exec_driver_sql("REVOKE UPDATE ON north_signal.accounts FROM north_signal_app")
        raise InjectedFailure

    with patch.object(private_db, "secure_migration", abort_after_upgrade):
        try:
            migrate(owner, private=True)
        except InjectedFailure:
            return
    raise AssertionError("The migration did not reach the planned rollback")
