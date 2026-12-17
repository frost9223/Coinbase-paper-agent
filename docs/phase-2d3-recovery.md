# Phase 2D.3: synthetic backup and recovery acceptance

## Running the recovery workflow

Once this workflow is on `main` and the owner confirms sufficient included Actions minutes,
open [Backup and Recovery Checks](https://github.com/frost9223/Coinbase-paper-agent/actions/workflows/recovery-tests.yml).
Tap **Run workflow**, choose **main**, then tap **Run workflow**. Record the run URL and commit.
Open **recovery → Synthetic encrypted dump and independent restore**. Check for the
encryption, invitation, restoration and cleanup results. A skipped job provides no recovery evidence.

On `main`, this is a separate manual run. Platform checks still invokes the recovery job
only on the two historical Phase 2D branches. Those branches predate invitation storage.
There is no push trigger. The ten-minute job uses a read-only checkout and uploads no dumps.
It builds a disposable image from `postgres:17-bookworm` and public packages, then runs
the rehearsal without network access as an unprivileged user with a read-only image and
temporary writable storage. Exact image and package versions can change.

The rehearsal creates two independent temporary clusters with private Unix
sockets and no TCP. It seeds synthetic data using the checked-in portfolio
migration and a minimal mock of Supabase Auth, plus the application schema created by its real Alembic migrations. It encrypts the actual pg_dump archive using AES-256, verifies
SHA-256 after decryption, stops the source, and restores into the independent
target after recreating fixture roles. It checks counts, two-owner isolation,
portfolio revisions, private schema ownership/RLS, denied client access and
runtime DDL denial. It also checks the account migration revision, synthetic password sign-in,
session version, subscription entitlement, identity link, mail queue and billing and quota records.

The [account rehearsal](../tests/recovery/flask_accounts.py) issues three synthetic
invitations and compares every stored field before and after restoration. An invited
Free account can open the backtest form once the sample pause lifts. A revoked Premium
account remains blocked. On the restored copy, a pending tester must verify their email
using the restored mail job before the original invitation works. The code works once,
the pause still applies, and revocation closes access in the same session.

The signing key exists only in the rehearsal process. The worker delivers to a temporary
local mailbox. Hosted inbox delivery, production backups, recovery of signing material,
managed Auth/Storage, global role backups and hosted TLS all need separate verification.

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
   account IDs, entitlements, session versions, identity links, invitation grants and revocations, queued mail and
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
