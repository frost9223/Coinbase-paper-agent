"""Opt-in private PostgreSQL boundary. No credentials or hosted writes at import."""
import re

import sqlalchemy as sa
from sqlalchemy.engine import make_url

SCHEMA = "north_signal"
APP_ROLE = "north_signal_app"
MIGRATION_ROLE = "north_signal_migrator"
CLIENT_ROLES = ("anon", "authenticated", "service_role")
GRANTS = {
    "accounts": "SELECT, INSERT, UPDATE",
    "identity_links": "SELECT, INSERT",
    "beta_invitations": "SELECT, INSERT, UPDATE",
    "account_mail": "SELECT, INSERT, UPDATE, DELETE",
    "usage_windows": "SELECT, INSERT, UPDATE, DELETE",
    "billing_events": "SELECT, INSERT",
}
TABLES = frozenset((*GRANTS, "alembic_version"))
PRE_BETA_TABLES = TABLES - {"beta_invitations"}


class BoundaryError(RuntimeError):
    """Safe, generic configuration or permission failure."""


def checked_url(value, role, *, require_tls=True):
    try:
        url = make_url(value)
        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+psycopg")
        username = url.username or ""
        if (
            url.drivername != "postgresql+psycopg"
            or username.split(".")[0] != role
            or not url.host or not url.database or not url.password
            or url.port not in (None, 5432)
            or set(url.query) - {"sslmode", "sslrootcert"}
            or (not require_tls and url.host not in ("localhost", "127.0.0.1", "::1"))
            or (require_tls and (
                url.query.get("sslmode") != "verify-full" or not url.query.get("sslrootcert")
            ))
        ):
            raise ValueError()
        return url
    except (ValueError, TypeError, sa.exc.ArgumentError):
        raise BoundaryError("Private PostgreSQL requires the designated role, session port and verified TLS.") from None


def account_store_status(engine, project_url):
    """Compare the installed engine with the portfolio project without connecting."""
    if engine.url.get_backend_name() == "sqlite":
        return "sqlite"
    mapping = engine.get_execution_options().get("schema_translate_map") or {}
    if mapping.get(None) != SCHEMA:
        return "unscoped"
    project = re.fullmatch(r"https://([a-z0-9]{20})\.supabase\.co", project_url or "")
    if not project:
        return "unverified"
    try:
        url = checked_url(engine.url, APP_ROLE)
    except BoundaryError:
        return "unverified"
    if url.database != "postgres":
        return "unverified"
    # Direct connections identify the project in the host. Shared session
    # poolers select it through the role suffix, never the regional host.
    direct = re.fullmatch(r"db\.([a-z0-9]{20})\.supabase\.co", url.host)
    if direct and url.username == APP_ROLE:
        target = direct[1]
    elif re.fullmatch(r"aws-\d+-[a-z0-9-]+\.pooler\.supabase\.com", url.host):
        target = url.username.partition(".")[2]
        if not re.fullmatch(r"[a-z0-9]{20}", target):
            return "unverified"
    else:
        return "unverified"
    return "same-project" if target == project[1] else "different-project"


def report_account_store(engine, project_url):
    """Emit fixed labels only. Leave connection timing to the application."""
    def emit(label):
        try:
            print(f"Account storage check: {label}", flush=True)
        except (OSError, ValueError):
            # A closed output stream must not interrupt startup or a checkout.
            pass

    status = account_store_status(engine, project_url)
    emit(status)
    if status != "same-project":
        return

    # private_engine installed its role, RLS and grant checks first. A failed
    # check aborts checkout before this listener can signal a usable connection.
    reported = False

    @sa.event.listens_for(engine, "engine_connect")
    def checked(conn):
        nonlocal reported
        if not reported:
            reported = True
            emit("private connection verified")


def role_check(conn, role):
    row = conn.execute(sa.text("""
        SELECT current_user AS active, session_user AS login,
               r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication AS elevated,
               EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member = r.oid) AS member
        FROM pg_catalog.pg_roles r WHERE r.rolname = current_user
    """)).mappings().one()
    if row["active"] != role or row["login"] != role or row["elevated"] or row["member"]:
        raise BoundaryError("Unexpected or elevated database role.")


def schema_check(conn, *, migration=False, allow_pre_beta=False):
    role_check(conn, MIGRATION_ROLE if migration else APP_ROLE)
    row = conn.execute(sa.text("""
        SELECT pg_catalog.pg_get_userbyid(n.nspowner) AS owner,
               pg_catalog.has_schema_privilege(n.oid, 'USAGE') AS can_use,
               pg_catalog.has_schema_privilege(n.oid, 'CREATE') AS can_create
        FROM pg_catalog.pg_namespace n WHERE n.nspname = :schema
    """), {"schema": SCHEMA}).mappings().first()
    if (not row or row["owner"] != MIGRATION_ROLE or not row["can_use"]
            or bool(row["can_create"]) != migration):
        raise BoundaryError("Private schema ownership or privileges are not configured.")
    objects = conn.execute(sa.text("""
        SELECT c.relname, c.relkind, pg_catalog.pg_get_userbyid(c.relowner) AS owner,
               c.relrowsecurity
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = :schema AND c.relkind IN ('r','p','v','m','f','S')
    """), {"schema": SCHEMA}).mappings().all()
    if any(row["owner"] != MIGRATION_ROLE or row["relkind"] != "r" for row in objects):
        raise BoundaryError("Unexpected private database object owner or type.")
    if not migration and any(not row["relrowsecurity"] for row in objects):
        raise BoundaryError("Private database row-level security is not enabled.")
    # Routines and user-defined triggers can execute code outside the expected
    # table/policy boundary. This schema needs neither.
    if conn.scalar(sa.text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_proc p
            JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = :schema
        ) OR EXISTS (
            SELECT 1 FROM pg_catalog.pg_trigger t
            JOIN pg_catalog.pg_class c ON c.oid = t.tgrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = :schema AND NOT t.tgisinternal
        )
    """), {"schema": SCHEMA}):
        raise BoundaryError("Unexpected private database routine or trigger.")
    names = {row["relname"] for row in objects}
    # The runtime role cannot read alembic_version. Accept the exact 0003 layout
    # only when invitations are off, and audit all its policies and grants.
    expected = PRE_BETA_TABLES if allow_pre_beta and names == PRE_BETA_TABLES else TABLES
    policies = conn.execute(sa.text("""
        SELECT tablename, policyname, roles::text AS roles, cmd, qual, with_check
        FROM pg_catalog.pg_policies WHERE schemaname = :schema
    """), {"schema": SCHEMA}).mappings().all()
    if any(row["policyname"] != "north_signal_backend" or row["tablename"] not in GRANTS
           for row in policies):
        raise BoundaryError("Unexpected private database access policy.")
    if not migration and (
        {row["tablename"] for row in policies} != expected - {"alembic_version"}
        or any(row["roles"] != "{north_signal_app}" or row["cmd"] != "ALL"
               or row["qual"] != "true" or row["with_check"] != "true" for row in policies)
    ):
        raise BoundaryError("Private database access policies are not ready.")
    if not names <= TABLES or (not migration and names != expected):
        raise BoundaryError("Unexpected or incomplete private database schema.")
    if migration:
        legacy = conn.scalar(sa.text("""
            SELECT EXISTS (
                SELECT 1 FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r','p')
                AND c.relname IN ('accounts','identity_links','account_mail','usage_windows',
                                  'billing_events','beta_invitations','alembic_version')
            )
        """))
        if legacy:
            raise BoundaryError("Legacy public account tables require a separate reconciliation plan.")
        if names and "alembic_version" not in names:
            raise BoundaryError("Existing private tables have no migration history.")
    return expected


def private_engine(value, *, require_tls=True, allow_pre_beta=False):
    url = checked_url(value, APP_ROLE, require_tls=require_tls)
    db = sa.create_engine(
        url, pool_pre_ping=True, pool_size=2, max_overflow=0, pool_timeout=5,
        hide_parameters=True, connect_args={"connect_timeout": 5},
        execution_options={"schema_translate_map": {None: SCHEMA}},
    )

    # Check at each checkout, not only on first connection. Application statements
    # use explicitly translated schema names and never fall back to public.
    @sa.event.listens_for(db, "engine_connect")
    def verify(conn):
        try:
            expected = schema_check(conn, allow_pre_beta=allow_pre_beta)
            verify_grants(conn, expected=expected)
            conn.rollback()
        except Exception:
            conn.rollback()
            raise sa.exc.OperationalError("Private database unavailable", None, BoundaryError("Private database preflight failed.")) from None

    return db


def migration_engine(runtime, migration, *, require_tls=True):
    app_url = checked_url(runtime, APP_ROLE, require_tls=require_tls)
    owner_url = checked_url(migration, MIGRATION_ROLE, require_tls=require_tls)
    if (app_url.host, app_url.port or 5432, app_url.database) != (
            owner_url.host, owner_url.port or 5432, owner_url.database
    ) or (app_url.username.partition(".")[2] != owner_url.username.partition(".")[2]):
        raise BoundaryError("Runtime and migration targets must match.")
    return sa.create_engine(owner_url, poolclass=sa.pool.NullPool,
                            hide_parameters=True, connect_args={"connect_timeout": 5})


def prepare_migration(conn):
    # Serialize before inspecting migration state; concurrent attempts must recheck.
    conn.execute(sa.text("SELECT pg_catalog.pg_advisory_xact_lock(763249102)"))
    schema_check(conn, migration=True)
    # Transaction-local, no public or user-controlled search path. pg_temp last.
    conn.execute(sa.text("SET LOCAL search_path TO north_signal, pg_temp"))
    if conn.scalar(sa.text("SELECT current_schema()")) != SCHEMA:
        raise BoundaryError("Private migration search path was not established.")
    for role in (APP_ROLE, *CLIENT_ROLES):
        if not conn.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = :role)"), {"role": role}):
            raise BoundaryError("Required database roles have not been provisioned.")


def secure_migration(conn):
    # All names below are fixed constants, not request or environment input.
    conn.execute(sa.text("REVOKE ALL ON SCHEMA north_signal FROM PUBLIC, anon, authenticated, service_role, north_signal_app"))
    conn.execute(sa.text("GRANT USAGE ON SCHEMA north_signal TO north_signal_app"))
    for table in sorted(TABLES):
        target = f"north_signal.{table}"
        conn.execute(sa.text(f"REVOKE ALL ON TABLE {target} FROM PUBLIC, anon, authenticated, service_role, north_signal_app"))
        conn.execute(sa.text(f"ALTER TABLE {target} ENABLE ROW LEVEL SECURITY"))
        if table in GRANTS:
            conn.execute(sa.text(f"DROP POLICY IF EXISTS north_signal_backend ON {target}"))
            conn.execute(sa.text(f"CREATE POLICY north_signal_backend ON {target} FOR ALL TO north_signal_app USING (true) WITH CHECK (true)"))
            conn.execute(sa.text(f"GRANT {GRANTS[table]} ON TABLE {target} TO north_signal_app"))
    # Migration metadata stays owner-only. No client role may access any table.
    verify_grants(conn)


def verify_grants(conn, *, expected=TABLES):
    # Explicit grants to unlisted roles must fail even when they do not affect
    # the effective privileges of the four named runtime/client roles today.
    # Every indirect membership path ends in a direct grant of a protected
    # role. Inspect both roles even when checking out a runtime connection.
    if conn.scalar(sa.text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_auth_members m
            JOIN pg_catalog.pg_roles r ON r.oid = m.roleid
            JOIN pg_catalog.pg_roles recipient ON recipient.oid = m.member
            WHERE r.rolname IN ('north_signal_app', 'north_signal_migrator')
              AND NOT (
                  recipient.rolname = 'postgres' AND recipient.rolcreaterole
                  AND NOT recipient.rolsuper AND m.admin_option
                  AND NOT m.inherit_option AND NOT m.set_option
                  -- Automatic creator grants are issued by the bootstrap role.
                  AND m.grantor = (SELECT relowner FROM pg_catalog.pg_class
                      WHERE oid = 'pg_catalog.pg_auth_members'::pg_catalog.regclass)
              )
        )
    """)):
        raise BoundaryError("Unexpected membership in a private database role.")
    if conn.scalar(sa.text("""
        WITH allowed AS (
            SELECT oid FROM pg_catalog.pg_roles
            WHERE rolname IN ('north_signal_app', 'north_signal_migrator')
        ), grants AS (
            SELECT x.grantee FROM pg_catalog.pg_namespace n
            CROSS JOIN LATERAL pg_catalog.aclexplode(n.nspacl) x
            WHERE n.nspname = 'north_signal'
            UNION ALL
            SELECT x.grantee FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) x
            WHERE n.nspname = 'north_signal'
            UNION ALL
            SELECT x.grantee FROM pg_catalog.pg_attribute a
            JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) x
            WHERE n.nspname = 'north_signal' AND a.attnum > 0
                AND NOT a.attisdropped
        )
        SELECT EXISTS (
            SELECT 1 FROM grants WHERE grantee NOT IN (SELECT oid FROM allowed)
        )
    """)):
        raise BoundaryError("Unexpected private database grant recipient.")
    # Audit the effective privileges of the named runtime and client roles.
    roles = conn.execute(sa.text("""
        SELECT r.rolname,
               pg_catalog.has_schema_privilege(r.oid, n.oid, 'USAGE') AS can_use,
               pg_catalog.has_schema_privilege(r.oid, n.oid, 'CREATE') AS can_create,
               pg_catalog.has_schema_privilege(r.oid, n.oid, 'USAGE WITH GRANT OPTION') AS can_grant
        FROM pg_catalog.pg_roles r CROSS JOIN pg_catalog.pg_namespace n
        WHERE n.nspname='north_signal'
          AND r.rolname IN ('north_signal_app','anon','authenticated','service_role')
    """)).mappings().all()
    if {row["rolname"] for row in roles} != {APP_ROLE, *CLIENT_ROLES}:
        raise BoundaryError("Required private database roles are missing.")
    if any(bool(row["can_use"]) != (row["rolname"] == APP_ROLE)
           or row["can_create"] or row["can_grant"] for row in roles):
        raise BoundaryError("Unexpected effective schema privileges.")
    privileges = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
    rows = conn.execute(sa.text("""
        SELECT r.rolname, c.relname, p.privilege,
               pg_catalog.has_table_privilege(r.oid, c.oid, p.privilege) AS allowed,
               pg_catalog.has_table_privilege(r.oid, c.oid, p.privilege || ' WITH GRANT OPTION') AS can_grant,
               CASE WHEN p.privilege IN ('SELECT','INSERT','UPDATE','REFERENCES')
                    THEN pg_catalog.has_any_column_privilege(r.oid, c.oid, p.privilege)
                    ELSE false END AS column_allowed,
               CASE WHEN p.privilege IN ('SELECT','INSERT','UPDATE','REFERENCES')
                    THEN pg_catalog.has_any_column_privilege(r.oid, c.oid, p.privilege || ' WITH GRANT OPTION')
                    ELSE false END AS column_grant
        FROM pg_catalog.pg_roles r
        CROSS JOIN pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),
                    ('TRUNCATE'),('REFERENCES'),('TRIGGER')) AS p(privilege)
        WHERE n.nspname='north_signal' AND c.relkind='r'
          AND r.rolname IN ('north_signal_app','anon','authenticated','service_role')
    """)).mappings().all()
    if len(rows) != len(roles) * len(expected) * len(privileges):
        raise BoundaryError("Private database grant audit is incomplete.")
    for row in rows:
        allowed = (row["rolname"] == APP_ROLE
                   and row["privilege"] in GRANTS.get(row["relname"], "").replace(",", "").split())
        if (bool(row["allowed"]) != allowed or row["can_grant"] or row["column_grant"]
                or (row["column_allowed"] and not allowed)):
            raise BoundaryError("Unexpected effective private table or column privilege.")
