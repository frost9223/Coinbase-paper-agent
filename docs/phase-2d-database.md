# Phase 2D: persistent private account database

Status: proposed development release. Nothing in this document authorizes provisioning, migrations, secret configuration or live data access.

## Architecture
Use the existing Supabase project frosty-ecosystem, subject to a separate approval and verification of current plan limits. Keep public.paper_portfolios and its existing owner-scoped policies unchanged. The Flask account database uses a new non-exposed schema north_signal. Application SQL is schema-qualified using SQLAlchemy schema translation; migration SQL runs with a transaction-local search path. Do not add north_signal to the Supabase Data API exposed schemas. Do not give the Flask application the Supabase postgres, service_role or migrator credential.

The proposed roles are north_signal_migrator (owns the schema and tables) and north_signal_app (runtime data access only). Both are non-superuser, non-bypass-RLS, non-creation and independent roles. The migration metadata table is owner-only. Client roles anon, authenticated and service_role have no private schema or table access. Application authorization stays server-side; a backend RLS policy allows the restricted application role to perform only its granted table operations. Identity linking, Apple, MailerSend, Stripe and AI provider configuration are separate activation gates.

| Table | Runtime privileges |
| --- | --- |
| accounts | SELECT, INSERT, UPDATE |
| identity_links | SELECT, INSERT |
| beta_invitations | SELECT, INSERT, UPDATE |
| account_mail | SELECT, INSERT, UPDATE, DELETE |
| usage_windows | SELECT, INSERT, UPDATE, DELETE |
| billing_events | SELECT, INSERT |
| alembic_version | none |

Revision `0004_beta_invitations` adds an empty table. It stores email and code digests, the issue time and claim deadline, a unique account reference after acceptance and the times of acceptance or revocation. The migration leaves existing accounts unchanged. Treat digests and invitation status as private data.

## Provisioning proposal (not an executable migration)
Review the schema and role inventory first. Confirm no existing north_signal schema or role names and no legacy account tables requiring transfer. Do not reuse or replace existing objects. Confirm the project identity and plan limits, and that the administrative operator can create a schema owned by the designated migration role. An authorized operator may later provision the roles initially as NOLOGIN, without elevated privileges or passwords in source. Review the [tested role and schema provisioning proposal](../tests/recovery/provisioning.PROPOSAL.sql).

An authorized administrator must review and adapt this proposal for the hosted role-management rules. In particular, schema creation may require an authorized administrator to hold or temporarily assume the designated owner role. Do not grant elevated memberships to the app or migration roles. If the administrator cannot provision them safely, stop. Enable role login and establish independently generated passwords only in the separately approved secure credential workflow. Do not paste secrets into source, command arguments, chat, screenshots or logs. The linked proposal has not been applied to Supabase.

## Configuration
Private storage remains off unless NORTH_DB_SCHEMA=north_signal is explicitly set. When enabled, DATABASE_URL must be an explicit PostgreSQL psycopg connection for north_signal_app. Use Supabase direct or session pooler on port 5432, not transaction pooler. For shared pooler, verify both users use the same project suffix. Use sslmode=verify-full and a trusted server CA file (sslrootcert); obtain the current official certificate and establish an approved storage location. Use distinct role passwords. Keep the migration-only NORTH_MIGRATION_DATABASE_URL exclusively in the approved one-shot environment, never in the long-lived Render web environment. Keep the stable NORTH_SESSION_SECRET secure.

Configuration names only:
- NORTH_DB_SCHEMA
- DATABASE_URL
- NORTH_MIGRATION_DATABASE_URL (one-shot only)
- NORTH_SESSION_SECRET

Migration command after separate authorization, with approved runtime and migration URL variables present:
```sh
python -m flask --app web db-upgrade
```

The command locks the migration transaction, rejects an unexpected schema, owner, role, object, policy or legacy public account table, runs Alembic to head, and grants/hardens the private tables in one transaction. No startup migration occurs. Runtime verifies schema and grants before account operations; failure must not fall back to SQLite or public tables. The existing unconfigured mode remains unchanged until the approved cutover.

## Backup and cutover checklist
1. Establish whether the current deployment actually contains accounts, including local SQLite, and whether any existing PostgreSQL database contains customer data. Do not assume empty or overwrite another database. Use an authorized read-only inventory, recording counts and schema revisions only.
2. Approve a maintenance window and stop account writes, mail delivery and webhook processing before any data transfer. Keep all new feature switches off.
3. Take a protected, encrypted backup of any existing account database, including metadata, IDs, hashes, billing references and identity mappings. For SQLite, use a consistent database backup rather than a filesystem copy during active writes. For PostgreSQL, use an approved schema-scoped logical backup with compatible pg_dump tooling and secure credential handling; do not include auth or unrelated public portfolio records in an app schema backup. Record backup time, location, checksum, revision and access owner, never its contents. Confirm storage and provider costs first.
4. Rehearse restoration on a disposable local PostgreSQL fixture. Verify account counts, IDs, references, session versions and subscription entitlements without exposing records or hashes in logs. If legacy data exists, design and test an explicit transfer; this PR does not implement legacy data import.
5. Separately authorize the schema/role provisioning and migration; verify the expected revision and RLS, effective grants, absence of client API exposure, and existing public portfolio policies. Use synthetic accounts to test isolation and restart persistence. Run Supabase security advisors after approved changes.
6. Only after successful rehearsal and verified backup, approve the Render configuration cutover. Never copy the migrator credential into the web environment. Verify website health, account routes, read/write operations and the exact release commit. Keep provider features off.

## Rollback and incident response
If migration fails, the PostgreSQL transaction should roll back; verify catalog state before attempting anything again. Do not DROP SCHEMA CASCADE or rerun blindly. If a cutover fails before new account writes, return to the previous verified configuration and release only after owner approval. If writes have occurred, stop writes and reconcile them before reverting; simply switching to SQLite can lose accounts, entitlement changes and queued email. Restore into an isolated target first, verify data integrity and access policies, then obtain approval to switch. Do not restore over the existing Supabase project or delete its portfolios. Rotate compromised credentials through the approved secret store and investigate logs without logging passwords or hashes. Backup restoration, infrastructure changes and rollback deployments require separate explicit authorization.

## Acceptance
Run Platform checks on north-signal-phase-2d only within included GitHub Actions usage. SQLite config tests run offline; private PostgreSQL tests require the disposable north_test loopback fixture, not Supabase. Verify all stages and exact SHA. Inspect migration ownership, RLS, blocked client access, rejected permission drift and persistence after reconnect. No production claims based on fixture results alone.

Official references:
- https://supabase.com/docs/guides/database/connecting-to-postgres
- https://supabase.com/docs/guides/api/securing-your-api
- https://supabase.com/docs/guides/platform/ssl-enforcement
