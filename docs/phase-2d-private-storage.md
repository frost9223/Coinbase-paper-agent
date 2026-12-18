# Phase 2D: private persistent account storage (unapplied proposal)

## Release boundary
NORTH_DB_SCHEMA defaults to blank, preserving existing database configuration. Setting it to north_signal requires an explicit verified PostgreSQL connection; no fallback to SQLite. Do not enable this mode, provision roles, change Render settings, or migrate hosted data without separate authorization. Preserve existing public paper_portfolios and its owner-scoped policies, and keep identity/Apple features off. Hosted storage and quota acceptance remain unverified.

## Verify the account database without submitting a form

On a separately approved release, check that the portfolio sign-in project on
`/paper` matches the intended Supabase project. Compare the project hostname
privately. Do not share page source, connection settings or screenshots. The
portfolio client and the Flask account database have independent configuration.

In Render, open the **web service → Logs** and filter for `Account storage check`
after the new build starts. Match the Gunicorn worker and deployment time to
the live revision. Ignore output from separate CLI processes. A web
process compares its installed SQLAlchemy engine to the configured portfolio
project without opening a connection. Only the following labels appear.

| Result | Meaning |
| --- | --- |
| `same-project` | The account engine maps to `north_signal` on the configured portfolio project. This is a configuration match. |
| `private connection verified` | A normal checkout on that matching engine passed the existing role, schema, policies and grants checks. This line appears once per process on first success. |
| `different-project` | The recognized account connection names another project. Stop and reconcile the sources. |
| `sqlite` or `unscoped` | The engine uses SQLite or lacks the private schema mapping. Preserve the actual source before making changes. |
| `unverified` or no startup result | Project identity remains unknown. Check the deployment, service type and endpoint format privately. |

The comparison recognizes a direct Supabase host or a shared AWS session pooler
on port 5432 with the application role, verified TLS and the default Postgres
database. A successful guest check can leave the second line absent. Neither
message establishes an exact migration revision, restart persistence or a
recoverable backup. Check those separately before migration. Do not restart
a service just to collect logs if its storage may be ephemeral.

## Role and schema proposal
Before executing any SQL, confirm the approved project's plan, quotas, backups, existing role names, schemas, permissions, role memberships and legacy account data. Confirm north_signal is not exposed by the Data API. Stop on conflicts or uncertain ownership. The [unapplied provisioning proposal](../tests/recovery/provisioning.PROPOSAL.sql) assumes the project's non-superuser `postgres` administrator has CREATEROLE and CREATE on the target database. In PostgreSQL 16 and later, each new protected role has a bootstrap-issued administrative membership back to its creator. The audit permits that membership only for the designated administrator with ADMIN true, SET false and INHERIT false. This administrator is trusted to manage roles. The transaction temporarily grants SET for schema ownership and revokes that separate grant before commit.

Separately provision unique login credentials using an approved secure mechanism (for example psql interactive password entry), and enable LOGIN only after provisioning. Never paste secrets into SQL history, chat, GitHub or logs. Neither role may inherit elevated roles. The runtime role must not own or create application tables. Verify that role creation and connection are supported on the existing plan; do not fall back to using the database owner on the web service. Audit inherited database-wide and other-schema privileges separately; do not globally revoke privileges or disrupt Supabase Auth/portfolio workloads.

## Connection and migration design
Use a dashboard-confirmed direct or session-pooler endpoint on port 5432, with sslmode=verify-full and the approved CA certificate path. Shared pooler custom usernames must follow the provider's role/project syntax; do not use the transaction pooler. Verify TLS, endpoint, role and plan limits separately before activation. Store only the restricted runtime DATABASE_URL in Render. NORTH_MIGRATION_DATABASE_URL is a separate migrator-role connection to the same endpoint, database and project, available only in a one-shot migration environment. Never store it in the web-service environment. Preserve the existing stable NORTH_SESSION_SECRET.

The runtime engine qualifies model queries explicitly and checks schema ownership, expected tables, RLS/policies and effective grants. The migration command serializes with an advisory transaction lock, rejects public legacy account tables and unknown/unversioned private objects, pins its search path and Alembic version schema, then applies existing revisions and table-specific grants in a single transaction. The runtime role accesses only needed application tables; migration metadata is owner-only. Client roles must have no direct or inherited private schema/table/column access. Server-side account authorization remains mandatory.

Official documentation:
- https://supabase.com/docs/guides/database/connecting-to-postgres
- https://supabase.com/docs/guides/platform/ssl-enforcement
- https://supabase.com/docs/guides/database/postgres/roles

## Rehearsal, backup and cutover gates
1. Run the branch's Platform checks using disposable fixtures. The role/isolation tests intentionally skip SQLite and must execute on PostgreSQL. Verify all stages and exact commit.
2. Inventory actual live Flask source storage using metadata and aggregate counts only. Verify existing revision, accounts, subscriptions, identity links and queued mail. Absence of Supabase tables does not prove live Flask storage is empty. Stop if source is unknown.
3. Plan a maintenance window, freeze writes and email delivery, retain source database and signing key, and create an encrypted access-controlled SQLite backup or PostgreSQL dump as appropriate. Verify checksums and restore to disposable storage. Confirm backup costs first; never store dumps, personal data or hashes in GitHub.
4. Rehearse provisioning and migrations on disposable PostgreSQL. Where data exists, separately review and rehearse a copy plan preserving IDs, password hashes, verified timestamps, billing IDs, entitlements and mail state. Verify constraints, aggregate counts and synthetic login; no blind overwrite.
5. Only after separately authorized hosted provisioning and backup, run the existing one-shot command with the migration-only connection in the approved environment:

```sh
python -m flask --app web db-upgrade
```

6. Verify revision `0004_beta_invitations`, seven private tables including migration history, six backend policies, RLS, effective grants including column grants, no public account copies, denial of runtime DDL and advisor findings. Test existing portfolio isolation using synthetic accounts in a separately approved environment. Keep all provider-dependent features disabled.
7. Only after separate cutover approval, configure the restricted runtime connection and NORTH_DB_SCHEMA=north_signal on Render. Verify sign-in, preserved entitlements and restart persistence. Do not enable MailerSend, Apple or Stripe provider actions as part of this cutover.

## Rollback
With invitations off, this release also supports the exact six-table layout from `0003_identity_links` with its existing policies and grants. The application role cannot read migration history. Verify the revision separately before enabling invitation access. Earlier builds expecting six tables will refuse the expanded schema. To pause invitations after an upgrade, keep a compatible build and disable the feature while maintaining the sample-only restriction. Preserve the invitation records, including revocations.

A failed migration transaction must leave the previous state unchanged. Stop on unexpected permissions, objects or data. Retain the last verified deployment and previous storage configuration plus a tested restore. If activation fails, freeze new writes, reconcile any new records, and revert application and storage under separate approval. Never silently fall back to empty SQLite, automatically drop the private schema, restore over live data, or duplicate mail/billing operations. Record only non-sensitive revisions, counts and test evidence.

No hosted migrations, role creation, credential changes, spending or production activation are authorized by this development branch.

## Phase 2D.1 acceptance additions (pending execution)

The prior Platform checks #5 passed on ef38100; that evidence does not cover
later commits. The added tests use the disposable PostgreSQL fixture and the
real Flask account/research/billing installation with the restricted runtime
role. Stripe and market data are mocked; account mail stays in a temporary
local inbox. The loopback TLS exception is test-only; hosted TLS is unverified.
The tests exercise registration, verification, login, subscription event
deduplication, entitlement revocation, fail-closed requests and rollback
after injected failures both on an empty schema and with existing data.
Additional checks reject unexpected routines, user-defined triggers and
explicit schema/table/column grants to unlisted roles. The application role's
backend policy permits all rows, so application authorization remains required.
Other schemas, database-wide privileges, actual hosted account inventory,
backup restoration and hosted provider/TLS behavior remain separate gates.
Run the existing manual-only Platform checks on the exact new head only after
confirming included Actions allowance; inspect PostgreSQL test names and skips.
Do not interpret authored tests as passing tests or enable any hosted feature.
