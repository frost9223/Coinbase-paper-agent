# NORTH SIGNAL AI ANALYTICS

## Scope
Continue the existing Flask paper-trading and analytics platform. Phase 1 PR #1 was merged into main at 3e9d45e and the main-branch Platform checks run reported success. Phase 2A PR #2 was merged into main at 7efe839 after verified Platform checks. Phase 2C PR #3 was merged and deployed at 30c6463. Phase 2D work is restricted to `north-signal-phase-2d` and its draft PR; keep main unchanged. Do not rebuild the application.

## Current milestone: Phase 2D
Install dependencies in an isolated environment using `requirements-render.txt`; install Playwright and aiosmtpd==1.4.6, and provision compatible Chromium and Node.js. Use a disposable local PostgreSQL instance matching `.github/workflows/platform-tests.yml` for database acceptance. Run `python tests/run_local_qa.py --postgres` only after verifying that the fixture is disposable and loopback-only. Without PostgreSQL, run `python tests/run_local_qa.py` and report the omitted stage. Dependency installation and compute must stay within authorized included usage; stop before charges. Use the existing runner's sanitized environment, synthetic market data, mocked external providers and temporary databases. Do not inherit provider secrets. Record exact test outcomes, skips and errors; never treat a skip as a pass. Fix regressions without removing features or weakening tests. Review private database isolation and migration safety, add disposable database tests, and commit only to north-signal-phase-2d. Keep identity and Apple flags off by default. Do not apply hosted migrations. Keep its PR draft; report unexecuted tests explicitly.

## Launch roadmap
1. Branch integration and baseline regression testing (Phase 2C passed; rerun on Phase 2D before acceptance).
2. Unified Supabase identity, Apple Sign In, server-side route protection and subscription entitlements.
3. Product validation: exports, risk controls, backtests, portfolio synchronization and AI analytics.
4. Commercial readiness: payment acceptance, market-data licensing, legal disclosures and onboarding.
5. Controlled private beta.
6. Approved production launch with monitoring and rollback.

Do not advance beyond the authorized Phase 2D scope without verified acceptance evidence and appropriate authorization. No merge into main, deployment, spending, external provider credentials, real-money trading or external account changes. Do not store secrets in repository files, logs or reports. Escalate blockers and distinguish verified results from assumptions.
