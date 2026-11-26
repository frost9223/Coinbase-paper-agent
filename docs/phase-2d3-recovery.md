# Phase 2D.3: synthetic backup and recovery acceptance

Status: prepared; PostgreSQL 17 recovery workflow not yet executed. PR #4 remains draft.
Baseline: Phase 2D.1 at 4f62e7a, Platform checks #6 (50 PostgreSQL tests passed).
The new commit requires fresh evidence.

## Running the recovery workflow

New workflows that only exist on a development branch cannot be directly manually
dispatched until present on the default branch. Therefore the existing manual
Platform checks workflow invokes Backup and Recovery Checks as a local reusable
workflow at the selected commit. Select north-signal-phase-2d only after the
owner confirms sufficient included Actions minutes for both jobs. No push
trigger, production secrets, uploaded dumps or hosted database connections.
The recovery job is branch-restricted, read-only checkout, ten-minute timeout.
It builds a disposable image from postgres:17-bookworm and public Debian
packages; the actual rehearsal runs without a network, as an unprivileged
user with read-only source mounts and temporary writable storage. The major
version is fixed; exact image/package versions are not pinned to immutable
digests and may change. Review results on the exact commit.

The rehearsal creates two independent temporary clusters with private Unix
sockets and no TCP. It seeds synthetic data using the checked-in portfolio
migration and a minimal mock of Supabase Auth, plus a representative private
account table. It encrypts the actual pg_dump archive using AES-256, verifies
SHA-256 after decryption, stops the source, and restores into the independent
target after recreating fixture roles. It checks counts, two-owner isolation,
portfolio revisions, private schema ownership/RLS, denied client access and
runtime DDL denial. Only synthetic data is involved. The full Flask migration
and permission audit are covered separately by Platform checks; full actual
Flask schema restore, Supabase managed Auth/Storage recovery, global role
backup, hosted TLS and production data restoration are NOT established.

## Production backup procedure (not authorized for execution)

1. Inventory the actual Flask account database, Supabase Auth/Storage and public
   portfolios without exporting personal data. Absence of account tables in
   Supabase does not establish that Render SQLite is empty.
2. Identify approved storage and compatible PostgreSQL client tools. Follow
   current Supabase CLI backup documentation, checking --help before commands.
   For SQLite use a consistent online backup, not a live filesystem copy.
   Keep managed Auth/Storage metadata, objects and signing configuration in
   their separately approved backup scopes. Do not obtain credentials here.
3. With separately approved maintenance and export access, take consistent
   backups inside owner-only encrypted storage; encrypt with a strong unique
   owner-held passphrase. Verify decryption and archive SHA-256. Keep protected
   off-site encrypted copies with key material separate. Do not put production
   data, plaintext archives, hashes of individual records or credentials in
   GitHub, CI, chat or logs. Stop if available no-cost secure storage is inadequate.
4. Restore only into an approved isolated environment; reconcile aggregate counts,
   account IDs, entitlements, session versions, identity links, queued mail and
   portfolio ownership. Do not send provider actions. Agree recovery time and
   recovery point objectives, retention and a maintenance window separately.
5. Review unapplied provisioning SQL in tests/recovery. Never reuse roles blindly,
   expose north_signal to the Data API, grant client access, or use the migrator
   credential in Render. Audit database-wide privileges (including PG17 MAINTAIN),
   role memberships, default grants and actual hosted TLS separately.
6. Render auto-deploys main. Do not merge before source persistence and tested
   backups are confirmed and deployment approved. A web /health check alone
   is not database readiness. Keep provider flags off and preserve the verified
   prior release. On failed cutover, freeze writes under approval, preserve and
   reconcile changes, then obtain approval for rollback. Never drop the schema
   or silently fall back to SQLite.

References:
- https://supabase.com/docs/guides/platform/backups
- https://supabase.com/docs/guides/platform/migrating-within-supabase/backup-restore
- docs/phase-2d-database.md
- docs/phase-2d-private-storage.md
