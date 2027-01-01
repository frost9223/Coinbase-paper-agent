# Phase 2D.3: synthetic backup and recovery acceptance

## Running the recovery workflow

The [Platform checks](../.github/workflows/platform-tests.yml) workflow runs recovery after the
platform job succeeds on pull requests, including drafts, and pushes to `main`.
Check the run for the exact revision first. To rerun recovery alone on `main`,
confirm sufficient included Actions minutes, open
[Backup and Recovery Checks](https://github.com/frost9223/Coinbase-paper-agent/actions/workflows/recovery-tests.yml),
tap **Run workflow**, choose **main**, then tap **Run workflow**.

Record the run URL and commit. Open **recovery → Synthetic encrypted dump and
independent restore**. Check for two encryption results, two public archive
checks and two isolated restores, plus rollback, retry, permission and portfolio
drift detection, the six-table comparison, invitation access and cleanup.
A skipped job provides no recovery evidence.

The ten-minute job uses a read-only checkout and uploads no dumps.
It builds a disposable image from `postgres:17-bookworm` and public packages, then runs
the rehearsal without network access as an unprivileged user with a read-only image and
temporary writable storage. Exact image and package versions can change.

The [PostgreSQL 17 rehearsal](../tests/recovery/rehearse_postgres.py) uses three
independent temporary clusters, private Unix sockets and no TCP. For each transfer
it exports a single read-only PostgreSQL snapshot. Three `pg_dump` processes share that
snapshot for the rows. The fixture keeps writers idle because PostgreSQL sequence
advances are outside the snapshot. Each archive has its
own temporary passphrase, AES-256 encryption and SHA-256 check after decryption.
The source stops before the target starts. The runner recreates the fixture roles
and restores each archive in a separate transaction, stopping at the first error.

| Restore order | Contents and acceptance |
| --- | --- |
| 1. Private accounts | `north_signal` restores independently into a fresh database. Mock Auth and public tables must still be absent. |
| 2. Mock Auth | Two synthetic user IDs and a helper for ownership policies. This fixture cannot back up hosted identities. |
| 3. Public data | Recreate the three application tables from the checked-in migrations. Restore the rows and both identity sequences. |

Before each dump the fixture creates an unrelated public table with a row and an
identity sequence. The public export selects only `paper_portfolios`, `waitlist`,
`feedback`, `waitlist_id_seq` and `feedback_id_seq`. Before encryption the runner
checks the archive listing for exactly three table data entries and two sequence
values. Missing, duplicate or additional entries fail the run.

Once mock Auth is available, the runner applies the [portfolio](../supabase/migrations/20261123002147_add_paper_portfolios.sql)
and [intake](../supabase/migrations/20261201235000_add_waitlist_and_feedback.sql)
migrations to the fresh target. They supply foreign keys, policies, grants and
intake triggers. The runner restores the entire data archive without filtering it
and checks that the unrelated table and sequence are absent. This tests recovery
against those exact definitions. Any hosted schema changes need separate review.

### Verifying portfolio contents

For each synthetic owner, an authenticated query without a user filter must
return exactly that owner's row with the expected revision. PostgreSQL compares
the full JSONB portfolio and returns a match flag. The first restored cluster
also tests three changes in separate transactions that roll back. A balance
stored as text, an extra field and an unexpected holding must each fail the
comparison. Both original portfolios must match again after rollback.

### Restoring a busy minute

The first restore loads two waitlist entries and four feedback entries. Before
the second dump, the fixture expands each table to 256 rows and places the 20
most recent rows first. The same intake triggers run throughout. Once 20 rows
from the past minute have loaded, the guard can reject even an older row at
position 21. A successful oldest-first restore alone misses this case.

The empty target has no concurrent writers. Before starting the public restore
transaction, the runner compares its database clock with the incoming dates.
A table with 20 or fewer rows needs no delay. For each larger table the 20th
newest row must be at least one minute old. The runner waits for the later of
those deadlines, at most one minute, and checks the clock again. It stops
before loading public data if the wait would be longer or the clock is still
behind. Neither the dates nor the submission limits change.

The synthetic test compares every row and both sequence values, then tests
client permissions and the live guards on the isolated copy. Do not use this
timing rule on a populated target or during ongoing writes. A hosted recovery
requires a separately approved plan and a rehearsal at the expected volume.

### Upgrade and restore sequence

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
field in memory, including anonymous responses. Both identity sequences deliberately
advance past the largest saved ID. A restore that resets them to that ID must fail.
Before backup and after each restore, the test checks sequence state, row-level security
and insert permissions on just the form columns for both anonymous and signed-in
clients. Each must be unable to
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

## Check an encrypted copy offline

An instruction sheet alone cannot recover a database. For each authorized archive,
keep the SHA-256 of the **encrypted file** in a separate trusted record at backup time.
Record its date, scope and database revision there. Keep the passphrase separately.
If the original digest is missing, confirm the source before relying on a copy.
Hashing the candidate file twice cannot establish that it matches the original.

Use an isolated Linux or macOS computer with Python 3.11+ and a GnuPG release
that supports `--no-symkey-cache`. In a private terminal, choose a regular file
on protected local storage. From the repo root run

```sh
python tests/recovery/verify_archive.py /path/to/copy.gpg
```

Enter the original 64-character checksum at the script prompt. Enter a passphrase
only in GnuPG's own prompt. The tool passes the same open file to GnuPG after
the checksum matches, discards decrypted output and prints no file contents.
It does not contact a database. A changed file, a failed decryption or a missing
confirmation stops the check. Preserve both copies and investigate any failure.

Success establishes that this copy matches the recorded bytes and decrypts.
It cannot prove that the archive contains the intended tables, that every
required file exists or that a restore works. Continue with the isolated
restore and reconciliation below before relying on the backup.

In CI the rehearsal checks each disposable encrypted copy and rejects a
truncated copy before it restores the original. It never uses a hosted archive.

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
   grants. Compare the live definitions with the reviewed migrations and account for
   any differences. Confirm the write freeze covers inserts and sequence changes.
   Never export the whole public schema or reuse the mock Auth procedure on a hosted project.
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
