-- PostgreSQL 17. Read-only supplement to the application's private grant audit.
-- Existing table grants cannot reveal what a newly created table would inherit.
WITH private_tables AS (
    SELECT oid
    FROM pg_catalog.pg_class
    WHERE relnamespace = 'north_signal'::regnamespace AND relkind = 'r'
), checked_roles AS (
    SELECT unnest(ARRAY['north_signal_app', 'anon', 'authenticated', 'service_role']::regrole[]) AS role_id
)
SELECT
    (SELECT count(*) FROM private_tables) AS tables_checked,
    (SELECT count(*)
     FROM pg_catalog.pg_default_acl d
     CROSS JOIN LATERAL pg_catalog.aclexplode(d.defaclacl) g
     WHERE d.defaclrole = 'north_signal_migrator'::regrole
       AND d.defaclobjtype = 'r'
       AND d.defaclnamespace IN (0, 'north_signal'::regnamespace)
       AND g.grantee <> d.defaclrole) AS extra_default_grants,
    (SELECT count(*)
     FROM checked_roles r CROSS JOIN private_tables t
     WHERE pg_catalog.has_table_privilege(r.role_id, t.oid, 'MAINTAIN')) AS maintenance_grants;
