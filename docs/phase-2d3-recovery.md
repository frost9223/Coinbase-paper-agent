# Phase 2D.3: synthetic backup and recovery acceptance

## Running the recovery workflow

After confirming sufficient included Actions minutes and the intended revision on `main`,
open [Backup and Recovery Checks](https://github.com/frost9223/Coinbase-paper-agent/actions/workflows/recovery-tests.yml).
Tap **Run workflow**, choose **main**, then tap **Run workflow**. Record the run URL and commit.
Open **recovery → Synthetic encrypted dump and independent restore**. Check for the
two encryption results and two isolated restore results, plus rollback, retry,
permission drift detection, the six-table comparison, invitation access and cleanup.
A skipped job provides no recovery evidence.

On `main`, this is a separate manual run. Platform checks still invokes the recovery job
only on the two historical Phase 2D branches. Those branches predate invitation storage.
There is no push trigger. The ten-minute job uses a read-only checkout and uploads no dumps.
It builds a disposable image from `postgres:17-bookworm` and public packages, then runs
the rehearsal without network access as an unprivileged user with a read-only image and
temporary writable storage. Exact image and package versions can change.

The [PostgreSQL 17 rehearsal](../tests/recovery/rehearse_postgres.py) uses three
independent temporary clusters, private Unix sockets and no TCP. For each transfer
it exports a single read-only PostgreSQL snapshot. Three `pg_dump` processes share that
snapshot so that all three archives represent the same point in time. Each has its
own temporary passphrase, AES-256 encryption and SHA-256 check after decryption.
The source stops before the target starts. The runner recreates the fixture roles
and restores each archive in a separate transaction, stopping at the first error.

| Restore order | Contents and acceptance |
| --- | --- |
| 1. Private accounts | `north_signal` restores independently into a fresh database. Mock Auth and public tables must still be absent. |
| 2. Mock Auth | Two synthetic user IDs and a helper for ownership policies. This fixture cannot back up hosted identities. |
| 3. Public data | Portfolios, waitlist, feedback and their protections. PostgreSQL already provides the public schema, so restore only its contents. |

1. Start at `0003_identity_links` with synthetic data in all five application tables,
   the portfolio and intake migrations and a minimal Supabase Auth fixture. Verify
   portfolio ownership, revisions, private grants and row-level security.
2. Restore the first set of archives. Run the real private upgrade and inject a failure
   after the new grants are applied. Verify that the original revision, records,
   permissions and policies survived the rollback. Retry without the fault and check
   that `0004_beta_invitations` has preserved every original row and added an empty
   invitation table. Disable the fixture migration login again.
3. Issue synthetic invitations and verify access. Capture every field of the five
   original tables and the invitation table in memory. Restore the second set of
   archives and compare the six tables before signing in again, since sign-in
   changes rate-limit counters. Then recheck access and portfolio isolation.

The [PostgreSQL 17 permission check](../tests/recovery/private_permissions.sql)
runs in a read-only transaction on each source and restored copy. It supplements
the existing checks of ownership, row policies and application grants.

| Result | Expected in the rehearsal |
| --- | --- |
| `tables_checked` | Six at revision 0003 and seven at 0004, including migration history. |
| `extra_default_grants` | Zero. New tables created by the migrator must not automatically grant privileges to others through global or private schema defaults. |
| `maintenance_grants` | Zero. Neither the application nor the three client roles may have effective `MAINTAIN` on a private table. |

The rehearsal introduces global and schema defaults, then direct and public
maintenance grants, in separate transactions that always roll back. Each must
change the expected count. Only the single catalog query is read-only.
Keep the grant exercises confined to the disposable clusters. For a separately
authorized inspection, check the actual migration revision independently.
Matching counts alone cannot establish the table identities or role configuration.

The [intake rehearsal](../tests/recovery/intake.py) compares every waitlist and feedback
field in memory, including anonymous responses. Before backup and after each restore,
it checks the next identity values, row-level security, and insert permissions on just
the form columns for both anonymous and signed-in clients. Each must be unable to
read, edit or delete submissions. Within a rolled-back transaction each table must
accept submissions up to 20 in the current minute and refuse the next with `PT429`.

The [PostgreSQL 16 compatibility test](../tests/test_private_db.py) also exercises
the [failed upgrade and retry](../tests/recovery/pre_beta.py) in Platform checks.
The rollback covers a failure before commit. It does not undo a committed migration.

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

1. Confirm the active Flask database and migration revision. Inventory portfolios,
   waitlist, feedback, Auth and Storage separately. Record aggregate counts only
   in a private location. Mark inaccessible sources unknown and stop before exporting.
   A successful health check or the presence of tables cannot identify the active store.
2. Identify approved storage and compatible PostgreSQL client tools. Follow
   current Supabase CLI backup documentation, checking --help before commands.
   For SQLite use a consistent online backup, not a live filesystem copy.
   For PostgreSQL, scope the private archive to the account schema. Approve a
   separate inventory of public tables, sequences, functions, triggers, policies and
   grants. The rehearsal assumes a disposable database with only project objects.
   Never copy its whole public schema or mock Auth procedure to a hosted project.
   Keep managed Auth/Storage metadata, objects and signing configuration in
   their separately approved backup scopes. Do not obtain credentials here.
3. With separately approved maintenance and export access, take consistent
   backups inside owner-only encrypted storage; encrypt with a strong unique
   owner-held passphrase. Verify decryption and archive SHA-256. Keep protected
   off-site encrypted copies with key material separate. Do not put production
   data, plaintext archives, hashes of individual records or credentials in
   GitHub, CI, chat or logs. Stop if available no-cost secure storage is inadequate.
4. Restore only into an approved isolated environment; reconcile aggregate counts,
   account IDs, entitlements, session versions, identity links, invitation grants
   and revocations, queued mail, portfolio ownership and private intake records.
   Confirm that new form submissions still work while client reads and changes
   are denied. Use synthetic probes only in isolation. Keep delivery, billing and
   all other provider actions off. Agree recovery time and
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
