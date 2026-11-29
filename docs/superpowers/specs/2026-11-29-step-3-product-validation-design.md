# Roadmap step 3: product validation — design

Status: draft for owner approval (2026-11-29). Branch `step-3-validation-plan`.

## Intent

The owner is following the launch roadmap in order. Step 2's code is done (PRs #11–#14 merged; Apple Sign In is built with its switch off). The two things left in step 2 are owner decisions: the Apple membership cost and the hosted North Signal migrations. Neither one blocks this step.

Step 3 comes before commercial readiness (step 4) and the private beta (step 5). By the end of it, every user-facing number and feature named on the roadmap should be **proven correct by tests that check results against values worked out by hand**, and anything those tests catch should be fixed. Beta users shouldn't be the first to find a wrong P&L, a stop that didn't fire, an export that doesn't add up, or someone else's portfolio.

The five areas, all of which already exist in code:

| Area | Where it lives today | Existing coverage |
|---|---|---|
| Backtests | `backtest.py` `simulate()`, `northsignal/analytics.py` (strategy lab) | `test_lab_matches_existing_engine_and_backtest_form`, quant-metrics test |
| Risk controls | Browser: `static/paper.js` `applySignal`, `static/positions.js`, `static/limit-orders.js`. Server: the same rules inside `simulate()` | `tests/paper_regression.mjs` (one case per rule) |
| Exports | Browser: `static/portfolio-view.js` (equity, trades and closed-position CSVs), `static/portfolio-backup.js` (JSON backup). Server: `backtest.fills_csv` | Reconcile, formula-neutralizing and backup-tamper cases |
| AI analytics | `northsignal/ai.py`, the `/analytics/explain` route in `northsignal/research.py` | Opt-in, limit and fallback tests; Coinbase data refused |
| Portfolio sync | `static/paper-account.js` `cloudPortfolios`, `supabase/migrations/20261123002147_add_paper_portfolios.sql`. **Live** on Supabase project `frosty-ecosystem`: table present, row-level security on, 1 row (checked read-only on 2026-11-29) | Mocked revision-conflict test only. README says the hosted policies have never been validated |

## Goals

1. **Backtests:** for hand-built candle sets, `simulate()` returns exactly the hand-computed fills, fees, slippage, cash, equity, drawdown, win rate, profit factor and buy-and-hold figures, with `Decimal` precision. Edge cases are covered: candle gaps (the `consecutive` reset), too few candles, warm-up, and the first and last candle.
2. **Risk controls:** each rule is tested exactly at its threshold, just under it and just over it, in both engines: stop loss, take profit, trailing stop, max-loss block, cooldown boundary, and limit order fill/expiry. When several exits trigger on the same candle, the order is fixed by tests: stop, then take profit, then trailing, then limit, then strategy. The two engines must agree on **which candle triggers and why**, given the same close sequence.
3. **Exports:** every CSV reconciles with the on-screen figures it came from, which means totals, realized P&L and counts. The JSON backup round-trips losslessly (export → validate → restore gives a deep-equal portfolio, settings and pending limit orders included). The backtest fills CSV matches `simulate()`'s fills row for row. Formula injection stays neutralized in every CSV, not just one.
4. **AI analytics:** the provider is never called unless all of these hold: AI enabled, key and model set, Premium access, under the daily limit, synthetic source, and an explicit request. The numbers sent to the provider equal the numbers shown on the page. Timeout, non-completed and empty responses all fall back to metrics-only with no error page. Output is capped. No real provider calls anywhere in tests.
5. **Portfolio sync:** the access rules in the Supabase migration are proven against a real disposable PostgreSQL 17 that has a minimal `auth` schema stand-in (`auth.users`, `auth.uid()` reading a settable claim). The tests prove these: a user reads and writes only their own row; anon gets nothing; another user's row can't be read, inserted, updated or claimed; `user_id` can't be changed on update; and unsupported product keys are rejected. Separately, a **read-only** comparison of the hosted policies, grants and constraints (`pg_policies`, `information_schema` privileges) against the migration file reports any drift. (A user can set their own row's `revision` to any value. That only affects their own conflict detection, so it's recorded as known rather than tested as a defect. This is my call.)

Each slice ends with the full local QA run (`python tests/run_local_qa.py --postgres`) green and the counts recorded, and a draft PR.

## Non-goals

- New features, strategies, products or chart types.
- Applying any migration to any hosted database, or changing hosted Supabase policies. Drift gets reported, not fixed.
- Turning on Apple, the identity bridge or AI in production. Spending money, or making a real AI provider call.
- Unifying the Supabase portfolio identity with the North Signal account. That's a step 4/5 question.
- Making the two engines fill at the same price. The difference is intentional and documented: the browser fills at the signal candle's close, and backtests fill at the next available open.

## Anti-goals (failure even if the tests pass)

- Weakening, deleting or skipping an existing test to get green.
- A fix that silently changes a number users see. Any fix that changes output gets called out in its PR with before/after values.
- Tests that copy the production formula instead of using independent, hand-worked values.
- Any write to hosted data, including the one live portfolio row.

## Constraints

- AGENTS.md working rules apply in full: named branch per slice, draft PRs, the sanitized QA runner, disposable loopback PostgreSQL, no secrets, no merges or deploys without owner approval, and skips are never counted as passes.
- The browser engine uses floats with a `1e-9` threshold tolerance. The server uses `Decimal`. Browser expectations are compared to within 1e-9. Server expectations are exact.
- GitHub Actions run only by manual dispatch. Each PR gets the `Platform checks` workflow dispatched once on its head.

## Approaches considered

- **A. One slice per area, each its own draft PR, in the order backtests → risk controls → exports → AI → sync (chosen by the owner).** Small reviews, and early slices catch engine bugs before the later ones build on them.
- B. Build sync first, then validate. Rejected: it builds on features nobody has proven, and it turned out sync already exists.
- C. Validate only, push sync to step 4. Rejected: sync is already live with real data and unproven access rules, which is the highest-stakes gap.

## Slices

| Slice | Branch | Delivers |
|---|---|---|
| 3a Backtests | `step-3a-backtests` | Hand-worked fixtures in `tests/fixtures/`, a new `tests/test_backtest_math.py`, fixes |
| 3b Risk controls | `step-3b-risk-controls` | Boundary cases in `tests/paper_regression.mjs` and `test_backtest_math.py`, plus a cross-engine trigger-agreement test (the same close sequence driven through both) |
| 3c Exports | `step-3c-exports` | Reconcile/round-trip tests (Node and Python), fixes |
| 3d AI analytics | `step-3d-ai` | Gate-matrix and payload-equality tests with a mocked `requests.post`, fixes |
| 3e Sync | `step-3e-sync` | `tests/test_supabase_policies.py` (the QA runner's disposable PostgreSQL plus an auth stand-in, added to `run_local_qa.py --postgres`; note the PG major version used, since hosted is 17). Drift check: the catalog queries are saved in `docs/step-3e-sync.md` and run read-only through the Supabase connector in the session. No connection string or script with credentials goes in the repo. Drift report goes in the PR |
| Close-out | on 3e's branch | AGENTS.md status, README coverage notes, roadmap artifact updated |

Slice 3a also replaces AGENTS.md's "Current milestone" section with step 3 and its slices. 3b reuses 3a's fixture format and test file.

**Pacing (owner, 2026-11-29):** slices run back to back while they come out clean. Each slice branches from the previous slice's branch, so the draft PRs stack. Work **stops and waits for the owner** when either of these happens:
- a test catches a real bug in product code, or
- a fix would change a number or behaviour users see.

The stop message names the bug, shows before/after values, and proposes the fix. The owner merges every PR. This supersedes AGENTS.md's step 2 rule ("do not start a later slice until the owner approves it") for step 3 only.

## Decided

- Slice order, one draft PR per slice (owner).
- Pacing: run on while clean; stop on a real bug or a user-visible change (owner).
- Fill-timing difference stays; tests compare trigger candle and reason across engines, not fill price (my call; already documented in README line 261 and the simulator docs).
- Hosted Supabase gets read-only catalog queries only (my call; matches AGENTS.md).

## Left to the builder

- Exact fixture candle values. Keep them small enough to compute by hand, and show the working in comments.
- Whether the cross-engine test runs the browser engine through Node from Python, or both engines from fixture JSON. Prefer shared fixture JSON read by both suites.
- How the `auth` stand-in sets the current user (a `set_config('request.jwt.claim.sub', …)` matching Supabase's `auth.uid()`).
- Where a found bug's fix goes, as long as it stays inside the slice's area. A bug outside the area gets ledgered and raised, not fixed in passing.
