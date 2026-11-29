# NORTH SIGNAL AI ANALYTICS

## Scope
Continue the existing Flask paper-trading and analytics platform. Do not rebuild the application.

## Status (verified against GitHub and Render on 2026-11-28)
- PR #1 (Phase 1) merged into main at 3e9d45e; main-branch Platform checks reported success.
- PR #2 (Phase 2A) merged into main at 7efe839 after verified Platform checks.
- PR #3 (Phase 2C) merged and deployed at 30c6463.
- PR #4 (Phase 2D, branch `north-signal-phase-2d`) merged into main at 38c5c6b.
- PR #5 (`phase-2d-account-recovery`) merged into main at c2118b3.
- PR #8 (`proxy-client-ip`) merged into main at 260dcec and deployed to the Render service `Coinbase-paper-agent`. It adds `NORTH_TRUSTED_PROXY_HOPS` (default 0, header ignored). On 2026-11-28 a temporary check (PR #9, since removed) showed Render requests arrive as `client, Cloudflare edge, Render internal router` in X-Forwarded-For, with the app socket on 127.0.0.1. With owner approval, `NORTH_TRUSTED_PROXY_HOPS=3` was set on Render. Re-check if Render's routing changes.
- Branch `north-signal-phase-2d` has no commits that are not already in main.
- Hosted database migrations have not been applied. The one-time migration service on Render is suspended, and it reported "no credentials configured" on its last run.
- Test results (verified from GitHub Actions step results on 2026-11-28; individual test counts and logs were not read):
  - `Platform checks` (workflow_dispatch) on main at 87f7b22: paper engine, SQLite, PostgreSQL, loopback SMTP and browser stages all succeeded. Its `recovery` job was skipped because that job only runs on the two Phase 2D branches.
  - `Backup and Recovery Checks` on `phase-2d-account-recovery` at 00c3bfa (the last commit merged in PR #5): disposable PostgreSQL 17 image build and synthetic encrypted dump and independent restore succeeded. This was not run on main itself.
  - Local QA (`python tests/run_local_qa.py --postgres`) on main at 260dcec on 2026-11-28: paper engine 15/15, Flask/SQLite 55 run with 12 PostgreSQL-only skips, PostgreSQL 55/55 with no skips, loopback SMTP and browser stages passed. Run with PostgreSQL 16 on loopback and Playwright 1.63, not CI's containers.
  - Both workflows run only by manual dispatch. Re-run them after any change; nothing runs automatically on push or merge.

## Current milestone
Roadmap step 2 (identity, route protection, entitlements), approved by the owner on 2026-11-28 in four slices, each a draft PR with all identity flags off:
1. Route protection and entitlements: merged (PR #11, f156b19) and live. One access level per endpoint in `northsignal/access.py`, enforced before each view; undeclared endpoints are refused. No change to who can reach what.
2. One session for both sign-in methods: merged (PR #12, 7da9dea) and live. Refresh every two minutes while the paper page is visible, an eight-hour absolute cap, strict revocation at refresh, unified sign-out. See `docs/phase-3b-session.md`.
3. Sign-up through Supabase, unlinking and account recovery: merged (PR #13, d28e750) and live. A verified Supabase sign-in can create an account or reclaim an unverified, unpaid one; unlink needs a password session. No migration. See `docs/phase-3c-signup-unlink.md`.
4. Apple Sign In: merged (PR #14, ff9c65d) and live with the Apple switch off; no Apple account, credential or spend. Hidden-email rules are pinned by tests, and the owner's Apple, Supabase and mail-sender setup is a runbook. The $99/year membership and turning it on are the owner's decision. See `docs/phase-3d-apple.md`.
All four slices are merged. Hosted migrations stay a separate owner decision. Roadmap step 3 (product validation) began on the owner's go-ahead on 2026-11-29.

## Working rules (unchanged)
- Install dependencies in an isolated environment using `requirements-render.txt`; Playwright, aiosmtpd==1.4.6, compatible Chromium and Node.js are needed for the full QA runner.
- Use a disposable local PostgreSQL instance matching `.github/workflows/platform-tests.yml` for database acceptance. Run `python tests/run_local_qa.py --postgres` only after verifying that the fixture is disposable and loopback-only. Without PostgreSQL, run `python tests/run_local_qa.py` and report the omitted stage.
- Dependency installation and compute must stay within authorized included usage; stop before charges.
- Use the existing runner's sanitized environment, synthetic market data, mocked external providers and temporary databases. Do not inherit provider secrets.
- Record exact test outcomes, skips and errors; never treat a skip as a pass.
- Fix regressions without removing features or weakening tests.
- Keep identity and Apple flags off by default.
- Do not apply hosted migrations.
- Work on a named feature branch, never directly on main. Open pull requests as drafts.

## Launch roadmap
1. Branch integration and baseline regression testing.
2. Unified Supabase identity, Apple Sign In, server-side route protection and subscription entitlements.
3. Product validation: exports, risk controls, backtests, portfolio synchronization and AI analytics.
4. Commercial readiness: payment acceptance, market-data licensing, legal disclosures and onboarding.
5. Controlled private beta.
6. Approved production launch with monitoring and rollback.

Do not advance beyond the authorized scope without verified acceptance evidence and appropriate authorization. No merge into main, deployment, spending, external provider credentials, real-money trading or external account changes without explicit owner approval. Do not store secrets in repository files, logs or reports. Escalate blockers and distinguish verified results from assumptions.
