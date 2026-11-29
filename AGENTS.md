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
Roadmap step 2 is complete in code: slices 1–4 merged (PR #11 f156b19, #12 7da9dea, #13 d28e750, #14 ff9c65d on 2026-11-29). Open owner decisions: the $99/year Apple Developer membership and turning Apple on (see `docs/phase-3d-apple.md`), and applying hosted migrations.

Roadmap step 3 (product validation), approved by the owner on 2026-11-29. Design: `docs/superpowers/specs/2026-11-29-step-3-product-validation-design.md`. Plan: `docs/superpowers/plans/2026-11-29-step-3-product-validation.md`. Five slices, each a draft PR stacked on the one before:
1. 3a Backtests: draft PR #15 (`step-3a-backtests`). `simulate()` matches hand-worked fixtures in `tests/fixtures/backtest_cases.json` to 12 decimal places.
2. 3b Risk controls: draft PR #16 (`step-3b-risk-controls`). Exit thresholds and precedence are pinned in both engines; `tests/fixtures/exit_paths.json` proves both engines exit on the same candle for the same reason.
3. 3c Exports: draft PR #17 (`step-3c-exports`). CSVs reconcile with the portfolio and analytics; backups round-trip every saved field and accept the pre-mark shape.
4. 3d AI analytics: draft PR #18 (`step-3d-ai`). Every gate, the provider payload, the five-per-day limit, the fallbacks and the 2,400-character cap.
5. 3e Portfolio sync: draft PR on `step-3e-sync`. Supabase access rules are proven on a disposable PostgreSQL (`tests/test_supabase_policies.py`); the hosted policies on `frosty-ecosystem` showed no drift in a read-only check on 2026-11-29 (`docs/step-3e-sync.md`).
Result: no product code changed. A fresh whole-branch review found three test gaps (UPDATE policy not isolated, browser float tolerance and backtest gap/warm-up rules unexercised); each was closed with a test proven to fail when its rule is broken. One small product issue is open for the owner: a whitespace-only AI answer renders an empty explanation and still uses a daily request (`northsignal/ai.py`). Local QA on `step-3e-sync` (PostgreSQL 16 on loopback, Chromium 1243): paper engine 50/50, Flask/SQLite 117 run with 22 PostgreSQL-only skips, PostgreSQL 117/117 with no skips, loopback SMTP and browser stages passed. The PRs are stacked and need the owner's review and merge in order (#15 first).
Pacing (owner, 2026-11-29): slices run back to back while clean. Stop and wait for the owner when a test catches a real bug in product code or a fix would change a number or behaviour users see. This replaces the step 2 "wait between slices" rule for step 3 only. Hosted migrations and hosted writes stay out of scope.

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
