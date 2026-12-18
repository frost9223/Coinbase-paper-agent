# NORTH SIGNAL AI ANALYTICS

## Scope
Continue the existing Flask paper-trading and analytics platform. Do not rebuild the application.

## Current milestone (2026-12-18)
Step 3 product validation is complete. [Roadmap evidence](docs/step-4-commercial-readiness.md#roadmap-evidence-as-of-2026-12-18) covers the deployed paper flow, Platform checks and the owner-confirmed outside trials. Keep feedback private.

Step 4 commercial readiness is in progress. The planned beta is free and invitation-only. PRs #30 through #39 are merged. The latest verified deployment is `9e61ff3` with the [sample-only pause](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50192409283) in effect. Before invitations, use the [account email check](docs/invitation-only-beta.md#check-account-email-before-enabling-invitations) with the expected state set to `offline`. Use the [account database verification guide](docs/phase-2d-private-storage.md#verify-the-account-database-without-submitting-a-form) to distinguish the configured project from a verified connection. The [recovery rehearsal](https://github.com/frost9223/Coinbase-paper-agent/actions/runs/50192312573) passed on main. [MailerSend Sandbox preparation](docs/mailersend-sandbox.md) is offline only. The Sandbox can deliver real mail. Provider setup, credentials, sending, hosted backup and [account email acceptance](docs/invitation-only-beta.md#check-account-email-before-enabling-invitations) still need separate approval. Keep checkout closed, invitations off and the simulator paused pending written market-data rights and release approval. Follow the [invitation checklist](docs/invitation-only-beta.md#prepare-an-approved-release) for backup, verification mail, migration 0004 and activation. Each hosted change still requires owner approval.

## Historical status (verified against GitHub and Render on 2026-11-28)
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

## Milestone history
Roadmap step 2 (identity, route protection, entitlements), approved by the owner on 2026-11-28 in four slices, each a draft PR with all identity flags off:
1. Route protection and entitlements: merged (PR #11, f156b19) and live. One access level per endpoint in `northsignal/access.py`, enforced before each view; undeclared endpoints are refused. No change to who can reach what.
2. One session for both sign-in methods: merged (PR #12, 7da9dea) and live. Refresh every two minutes while the paper page is visible, an eight-hour absolute cap, strict revocation at refresh, unified sign-out. See `docs/phase-3b-session.md`.
3. Sign-up through Supabase, unlinking and account recovery: merged (PR #13, d28e750) and live. A verified Supabase sign-in can create an account or reclaim an unverified, unpaid one; unlink needs a password session. No migration. See `docs/phase-3c-signup-unlink.md`.
4. Apple Sign In: merged (PR #14, ff9c65d) and live with the Apple switch off; no Apple account, credential or spend. Hidden-email rules are pinned by tests, and the owner's Apple, Supabase and mail-sender setup is a runbook. The $99/year membership and turning it on are the owner's decision. See `docs/phase-3d-apple.md`.
All four slices are merged. Hosted migrations stay a separate owner decision. Roadmap step 3 (product validation) began on the owner's go-ahead on 2026-11-29.

Roadmap step 3 (product validation), approved by the owner on 2026-11-29. Design: `docs/superpowers/specs/2026-11-29-step-3-product-validation-design.md`. Plan: `docs/superpowers/plans/2026-11-29-step-3-product-validation.md`. Five slices, merged in order on 2026-11-30 with the owner's approval:
1. 3a Backtests: merged (PR #15). `simulate()` matches hand-worked fixtures in `tests/fixtures/backtest_cases.json` to 12 decimal places.
2. 3b Risk controls: merged (PR #16). Exit thresholds and precedence are pinned in both engines; `tests/fixtures/exit_paths.json` proves both engines exit on the same candle for the same reason.
3. 3c Exports: merged (PR #17). CSVs reconcile with the portfolio and analytics; backups round-trip every saved field and accept the pre-mark shape.
4. 3d AI analytics: merged (PR #18). Every gate, the provider payload, the five-per-day limit, the fallbacks and the 2,400-character cap.
5. 3e Portfolio sync: merged (PR #19). Supabase access rules are proven on a disposable PostgreSQL (`tests/test_supabase_policies.py`); the hosted policies on `frosty-ecosystem` showed no drift in a read-only check on 2026-11-29 (`docs/step-3e-sync.md`).
Result: no product code changed. A fresh whole-branch review found three test gaps (UPDATE policy not isolated, browser float tolerance and backtest gap/warm-up rules unexercised); each was closed with a test proven to fail when its rule is broken. The one small product issue found then (a whitespace-only AI answer rendered an empty explanation) is fixed on branch `north-signal-10-upgrades`: such an answer now shows the provider fallback note, and, like every failed call, still counts toward the daily cap. Before merging, main's newer work (PRs #20–#24) was merged into the stack and the combined result passed local QA (PostgreSQL 16 on loopback, Chromium 1243): paper engine 50/50, Flask/SQLite 128 run with 22 PostgreSQL-only skips, PostgreSQL 128/128 with no skips, loopback SMTP, browser and live check proof stages passed. The remaining outside trials and feedback were confirmed on 2026-12-17.
Step 4 upgrades (owner asked for ten upgrades and their deployment on 2026-12-01), branch `north-signal-10-upgrades`: `/terms` and `/privacy`; a "Paper trading only — not financial advice" notice on every page except the owner-only live pages; an early-access waitlist (home and pricing) and a tester feedback form (`/feedback`, linked from /paper) that save to Supabase through `northsignal/intake.py`, with the additive migration `supabase/migrations/20261201235000_add_waitlist_and_feedback.sql` (insert-only for the publishable key, 20 rows a minute per table); a "How it works" section and paper-only FAQ on the home page; a plan comparison and pricing FAQ; a dismissible "Start here" guide on /paper; link previews plus `noindex` and `robots.txt` for the private beta; one branded 404 page that is identical for switched-off live pages; and the AI fix above. Prices, plans, limits and live code are unchanged. The live check gained a step for the disclaimer and legal pages (11 steps). Feedback rows are the place to record the three outside testers for step 3.
Deployed 2026-12-02 00:09 UTC at 683171f (Render deploy dep-dc7m2u1srm7s739lt7q0, live, clean gunicorn boot, Render's post-deploy GET / answered 200 with the new page's exact byte count). With the owner's 2026-12-01 deploy approval, that one migration was applied to `frosty-ecosystem` as `add_waitlist_and_feedback`; checked afterwards: RLS on, anon holds INSERT on the form columns only, one policy and one guard trigger per table, no new security-advisor findings, and a rolled-back insert as anon succeeded while its read was refused (0 rows kept). Before deploying: local QA passed (paper engine 50/50, Flask/SQLite 196 run with 31 PostgreSQL-only skips, PostgreSQL 196/196, SMTP, browser, live check proof), and the suite also passed 196/196 on Python 3.14 (Render's runtime). GitHub Actions were not run: this session had no GitHub API access. Other hosted migrations still need their own owner decision.
Pacing (owner, 2026-11-29): slices run back to back while clean. Stop and wait for the owner when a test catches a real bug in product code or a fix would change a number or behaviour users see. This replaces the step 2 "wait between slices" rule for step 3 only. Hosted migrations and hosted writes stay out of scope.

## Working rules (unchanged)
- Install dependencies in an isolated environment using `requirements-render.txt`; Playwright, aiosmtpd==1.4.6, compatible Chromium and Node.js are needed for the full QA runner.
- Use a disposable local PostgreSQL instance matching `.github/workflows/platform-tests.yml` for database acceptance. Run `python tests/run_local_qa.py --postgres` only after verifying that the fixture is disposable and loopback-only. Without PostgreSQL, run `python tests/run_local_qa.py` and report the omitted stage.
- Dependency installation and compute must stay within authorized included usage; stop before charges.
- Use the existing runner's sanitized environment, synthetic market data, mocked external providers and temporary databases. Do not inherit provider secrets.
- Record exact test outcomes, skips and errors; never treat a skip as a pass.
- Fix regressions without removing features or weakening tests.
- After a deploy, run the `Live paper-flow check` workflow (manual dispatch; default site is the Render URL). It runs `tests/live_smoke.py` in guest mode: no sign-in, no secret, nothing written to the site's database. `tests/live_smoke_local.py` proves the check passes on a healthy app and fails when prices are down, and runs in Platform checks and local QA.
- Keep identity and Apple flags off by default.
- Do not apply hosted migrations.
- Work on a named feature branch, never directly on main. Open pull requests as drafts.

## Boundaries (owner-set 2026-11-29)
These add to the rules above and never loosen them.
- Paper trading is the product. Paper and live code paths stay separate: no shared keys, config, or a switch that turns one into the other. No live Coinbase keys in the repo or CI.
- Exception (owner-approved 2026-11-30): one View-only live key may be set on the Render service as `COINBASE_LIVE_API_KEY_NAME` and `COINBASE_LIVE_API_PRIVATE_KEY`, read only by `northsignal/live.py` for the password-gated `/live-balances` page. That module lists balances and nothing else: it refuses keys that can trade or transfer, imports no paper code, and no paper code reads it.
- Live trading (owner-approved 2026-11-30, PR #25): a second key with Trade permission and never Transfer may be set on the Render service as `COINBASE_LIVE_TRADE_API_KEY_NAME` and `COINBASE_LIVE_TRADE_API_PRIVATE_KEY`, IP-locked to Render's outbound addresses and read only by `northsignal/live_trade.py` for the password-gated `/live-trade` pages. Every order is a market order the owner previews on Coinbase and confirms with a single-use token; nothing places orders on its own. The owner sets `NORTH_LIVE_TRADING`, the products and the per-order and per-day dollar limits on Render; code never sets, suggests or defaults them. The module imports no paper code and no paper code reads it. It places one order at a time and refuses to trade when the server runs more than one web process, so keep `WEB_CONCURRENCY` at 1. Automated or unconfirmed orders, other order types, transfers, or a third live key need new owner approval.
- The owner chooses investments, amounts, and limits. Do not pick assets, set position sizes, or change risk limits on the owner's behalf.
- The GitHub repository is public. Keep the Render service, Supabase project, dashboards, and tester data private. Do not share private links or grant outside access to private services or data.
- Do not delete data. No dropping or truncating tables, deleting rows, deleting branches, or force-pushing. Disposable test accounts may be lost; beta or real user data may not.
- Do not echo, log, or paste `DATABASE_URL`, keys, or passwords, including in PR descriptions and reports.

## How to work
- Build the smallest polished version that does the whole job. No speculative features.
- Trace problems through the actual Actions run, Render logs, or Supabase logs, and cite the line that shows the cause.
- After any change, test the main interaction: load `/paper`, sign in, and run a paper trade end to end.
- "Continue" means resume from the last verified step. "Done" means move to the next step.
- Ask only when the answer would change the result; otherwise choose, proceed, and note the choice.

## Acceptance for the current goal (approved by the owner 2026-11-29)
A step is done only when every item has linked evidence (PR, Actions run, deployed URL, or doc).
- Step 3, product validation: the main paper-trading flow runs end to end on https://coinbase-paper-agent.onrender.com/paper; its automated tests pass in GitHub Actions; at least three outside users have tried it and their feedback is written down.
- Step 4, commercial readiness: pricing and plan tiers defined; terms, privacy, and a visible "Paper trading only — not financial advice" disclaimer live; signup or waitlist writes to Supabase; a landing page explains the product.
- The goal criteria above don't complete roadmap step 4 on their own. Payment acceptance and market-data licensing stay open owner decisions and must be settled before step 5 (private beta).

## Reporting
End every session with three lists: Verified (what was tested and the link or log), Open (unresolved items with the next concrete action), and Needs owner (exact link, exact button or field, and what the owner should see afterward; assume an iPhone). Include the working URL for anything deployed.

## Launch roadmap
1. Branch integration and baseline regression testing.
2. Unified Supabase identity, Apple Sign In, server-side route protection and subscription entitlements.
3. Product validation: exports, risk controls, backtests, portfolio synchronization and AI analytics.
4. Commercial readiness: payment acceptance, market-data licensing, legal disclosures and onboarding.
5. Controlled private beta.
6. Approved production launch with monitoring and rollback.

Do not advance beyond the authorized scope without verified acceptance evidence and appropriate authorization. No merge into main, deployment, spending, external provider credentials, real-money trading or external account changes without explicit owner approval. Do not store secrets in repository files, logs or reports. Escalate blockers and distinguish verified results from assumptions.
