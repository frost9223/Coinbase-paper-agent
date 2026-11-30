# Roadmap Step 3: Product Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prove backtests, risk controls, exports, AI analytics and portfolio sync correct against hand-worked values, fix what the tests catch, and ship each area as a stacked draft PR.

**Architecture:** Validation tests sit next to the existing suites. New Python tests go in `tests/` (picked up by `unittest discover`). New Node tests are modules imported from `tests/paper_regression.mjs`, the way `bridge_session.mjs` already is. Shared expected values live in `tests/fixtures/*.json`, so the Python and Node suites assert the same numbers. Product code changes only when a test catches a bug, and that triggers the pacing stop (see Global Constraints).

**Tech Stack:** Python 3 `unittest` + Flask test client + SQLAlchemy/psycopg; Node 22 `node:test`; PostgreSQL 16 (local disposable) for policy tests; the Supabase connector for read-only hosted catalog queries.

**Spec:** `docs/superpowers/specs/2026-11-29-step-3-product-validation-design.md`

## Global Constraints

- **Pacing:** slices run back to back. **Stop and wait for the owner** if a test catches a real bug in product code, or if a fix would change a number or behaviour users see. The stop message names the bug, shows before/after values, and proposes the fix. Ledger it as `Task N: STOP — <finding>`.
- **Validation tests are expected to PASS on first run** (the code already exists). Every new test file gets one **mutation check**: temporarily change one expected value, watch the test FAIL, then restore it. That stands in for "watch it fail".
- Independent values only. Expected numbers come from the fixtures below, which were computed by a separate Fraction-based reference and never by calling the code under test.
- Server values: `Decimal`, compared after `.quantize(Decimal("1e-12"))`. Browser values: floats, compared with `Math.abs(a - b) < 1e-9`.
- AGENTS.md working rules apply. Named branch per slice, each branched from the previous slice's branch. Draft PRs. No merge, deploy, hosted migration, hosted write, spending or real provider call. The sanitized QA runner only. Skips never count as passes.
- Never weaken, delete or skip an existing test.
- Commits end with:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_017FM8aKWYNM1sCN6Rq9Tpxa`. PR bodies end with the Claude Code attribution line and the session URL.
- Full QA command (used by every task-done): `PATH=/home/claude/qa-venv/bin:$PATH python tests/run_local_qa.py --postgres --browser-executable /opt/pw-browsers/chromium-1243/chrome-linux64/chrome > /tmp/qa.log 2>&1; sed -n '/=== QA summary ===/,$p' /tmp/qa.log`. Expected: every stage `PASS`, exit 0.

## Review Focus

1. **A backtest window with too few candles** (new pair, outage). The user expects an error message on the page, not a 500. Pinned in Task 1.
2. **A price landing exactly on a stop, take-profit or trailing threshold.** The user expects the exit to fire, despite float rounding. Pinned in Task 3 and Task 4.
3. **Restoring a backup made before newer fields existed** (no `exitRules`, `equityHistory`, `pendingLimitOrder`). The user expects it to be accepted. Pinned in Task 6.
4. **Two devices saving at once.** The stale save must change nothing at the database level, not only in the browser mock. Pinned in Task 9.
5. **The AI provider returning an oversized or empty answer.** The user expects a capped answer, or the metrics-only fallback with no error page. Pinned in Task 8.

---

### Task 0: QA environment and baseline

**Files:** none in the repo. Creates `/home/claude/qa-venv` and a disposable PostgreSQL in `/tmp/qa-pg`.

- [ ] **Step 1: Install dependencies in an isolated environment**

Run: `cd /home/claude && python3 -m venv qa-venv && ./qa-venv/bin/pip install -q -r coinbase-paper-agent/requirements-render.txt aiosmtpd==1.4.6 playwright && ./qa-venv/bin/pip list 2>/dev/null | grep -ciE "^(flask|sqlalchemy|psycopg|playwright|aiosmtpd) "`
Expected: `5`

- [ ] **Step 2: Start a disposable loopback PostgreSQL matching `platform-tests.yml`**

Read the `services.postgres` block of `.github/workflows/platform-tests.yml` for user, password and database (`north_test` / `disposable_test_password` / `north_test`). `initdb` into `/tmp/qa-pg/data` as the `postgres` OS user (or the current user if that user doesn't exist), start it with `listen_addresses=127.0.0.1 -p 5432`, and create that role as `SUPERUSER` and that database.
Run: `psql postgresql://north_test:disposable_test_password@127.0.0.1:5432/north_test -tAc "select current_setting('listen_addresses'), rolsuper from pg_roles where rolname=current_user"`
Expected: `127.0.0.1|t`

- [ ] **Step 3: Baseline full QA on the plan branch**

Run: the full QA command (Global Constraints).
Expected: all stages PASS. Record the counts from `/tmp/qa.log` (paper engine N/N, SQLite run/skips, PostgreSQL run/skips) in the ledger as `Baseline: …`. If anything fails here, **stop**: it's a pre-existing break.

---

## Slice 3a — Backtests (branch `step-3a-backtests` from `step-3-validation-plan`)

### Task 1: Backtest math against hand-worked fixtures

**Files:**
- Create: `tests/fixtures/backtest_cases.json`
- Create: `tests/test_backtest_math.py`

**Interfaces:**
- Consumes: `backtest.simulate(prices, start, budget, stop_loss, take_profit, step, slippage_bps, fast, slow, trailing_stop, cooldown_minutes, max_loss_percent)`; `backtest.fills_csv(...)`.
- Produces: `tests/test_backtest_math.py` helpers `load_case(name) -> dict` and `run_case(case, **overrides) -> dict` (builds `(t, Decimal(open), Decimal(close))` tuples from `case["t"]` offsets plus `BASE_T = 1735689600`, and calls `simulate(bars, BASE_T, budget=Decimal(case["budget"]), step=60, fast=case["fast"], slow=case["slow"], **rule kwargs)`). Tasks 4, 5 and 7 reuse these and the fixture format.

- [ ] **Step 1: Write `tests/fixtures/backtest_cases.json`**

All cases: `fast` 2, `slow` 3, `budget` "100", `t` is the offset in seconds from `BASE_T`, fee 0.6%, starting cash 1000.

```json
{
  "crossover_loss": {
    "fast": 2, "slow": 3, "budget": "100",
    "t":     [0,60,120,180,240,300,360,420,480,540],
    "open":  [100,100,100,100,100,112,121,118,88,79],
    "close": [100,100,100,100,110,120,120,90,80,80],
    "rules": {},
    "expect": {"equity":"977.634194831014","drawdown":"2.868308925195","realized_pnl":"-22.365805168986",
               "win_rate":"0E-12","profit_factor":"0E-12","hold_equity":"979.522862823062",
               "hold_drawdown":"3.900916715428","buys":1,"sells":1,
               "fills":[[300,"BUY","Crossover","112"],[480,"SELL","Crossover","88"]]}
  },
  "crossover_loss_slippage_50bps": {
    "fast": 2, "slow": 3, "budget": "100",
    "t":     [0,60,120,180,240,300,360,420,480,540],
    "open":  [100,100,100,100,100,112,121,118,88,79],
    "close": [100,100,100,100,110,120,120,90,80,80],
    "rules": {"slippage_bps":"50"},
    "expect": {"equity":"976.861715280457","drawdown":"2.893936629441","realized_pnl":"-23.138284719543",
               "win_rate":"0E-12","profit_factor":"0E-12","hold_equity":"979.127226689614",
               "hold_drawdown":"3.883770403145","buys":1,"sells":1,
               "fills":[[300,"BUY","Crossover","112.56"],[480,"SELL","Crossover","87.56"]]}
  },
  "win_loss_with_gap": {
    "fast": 2, "slow": 3, "budget": "100",
    "t":     [0,60,120,180,240,300,360,420,480,540,600,660,780,840,900,960,1020,1080,1140,1200],
    "open":  [100,100,100,100,100,105,111,121,131,124,116,109,104,104,104,104,104,113,105,97],
    "close": [100,100,100,100,104,110,120,130,125,115,110,104,104,104,104,104,112,106,98,96],
    "rules": {},
    "expect": {"equity":"993.975146173109","drawdown":"2.843981335407","realized_pnl":"-6.024853826891",
               "win_rate":"50.000000000000","profit_factor":"0.603190421012","hold_equity":"995.427435387674",
               "hold_drawdown":"3.283755070504","buys":2,"sells":2,
               "fills":[[300,"BUY","Crossover","105"],[600,"SELL","Crossover","116"],
                        [1080,"BUY","Crossover","113"],[1200,"SELL","Crossover","97"]]}
  },
  "stop_loss_exit": {
    "fast": 2, "slow": 3, "budget": "100",
    "t":     [0,60,120,180,240,300,360,420,480,540],
    "open":  [100,100,100,100,100,130,121,125,127,128],
    "close": [100,100,100,100,110,120,125,127,128,129],
    "rules": {"stop_loss":"5"},
    "expect": {"equity":"991.966661569047","drawdown":"0.824285058878","realized_pnl":"-8.033338430953",
               "win_rate":"0E-12","profit_factor":"0E-12","hold_equity":"1028.230616302187",
               "hold_drawdown":"0.059642147117","buys":1,"sells":1,
               "fills":[[300,"BUY","Crossover","130"],[360,"SELL","Stop loss","121"]]}
  }
}
```

Add a top-level `"_how"` string saying that these values came from an independent Fraction-based reference (signal at close i from SMA(fast) − SMA(slow) sign change, requiring more than `slow` consecutive one-minute candles; fill at the next open ± slippage; buy units = budget / (price × 1.006); sell proceeds = units × price × 0.994).

- [ ] **Step 2: Write `tests/test_backtest_math.py`**

`class BacktestMath(unittest.TestCase)` with one `subTest` per fixture case in `test_cases_match_hand_worked_values`. For each case, compare every `expect` key except `fills` and the counts after quantizing the result to 1e-12 (`str(result[k].quantize(Decimal("1e-12")))`). Compare `buys`/`sells` exactly. Map fills to `[int(f["time"].timestamp()) - BASE_T, f["side"], f["reason"], f["price"]]` and compare with `Decimal(price)` equality.

Also `test_pnl_is_equity_minus_starting_cash`: for every case, `result["pnl"] == result["equity"] - Decimal("1000")` and `result["hold_pnl"] == result["hold_equity"] - Decimal("1000")`.

Also `test_backtest_page_reports_too_few_candles_without_500` (Review Focus 1). In a `PlatformCase` subclass (import `PlatformCase` from `tests.test_platform`, or `from test_platform import PlatformCase` matching how discover loads it), patch `backtest.historical_prices` to raise `ValueError("No candles in the selected window")`, then GET `/backtest` with the form's default query for BTC-USD. Assert `status_code != 500` and that the page contains an error message. Read `backtest.index` to get the exact query string the form submits.

- [ ] **Step 3: Run**

Run: `cd /home/claude/coinbase-paper-agent && /home/claude/qa-venv/bin/python -m unittest tests.test_backtest_math -v 2>&1 | tail -5`
Expected: `OK`, 3 tests. A FAIL is a finding: apply the pacing stop.

- [ ] **Step 4: Mutation check**

Change `crossover_loss.expect.equity` to `"977.634194831015"`, rerun Step 3, see one FAIL, then restore it and rerun to `OK`.

- [ ] **Step 5: Commit** — `git add tests/fixtures/backtest_cases.json tests/test_backtest_math.py` with message `Pin backtest math to hand-worked fixtures`.

### Task 2: Step 3 milestone in AGENTS.md, slice 3a PR

**Files:** Modify `AGENTS.md` (the "Current milestone" section).

- [ ] **Step 1:** Mark step 2 complete in one line: slices 1–4 merged (PR #14 at ff9c65d), with Apple membership and hosted migrations as open owner decisions. Replace the section body with "Roadmap step 3 (product validation), approved by the owner on 2026-11-29", list the five slices with branches as in the spec's Slices table, mark 3a current, and add the pacing rule copied from the spec. Link the spec and this plan.
- [ ] **Step 2:** Commit `Make roadmap step 3 the current milestone`. Push with `git -c push.negotiate=true push -u origin step-3a-backtests`. Open a draft PR via `gh api repos/frost9223/coinbase-paper-agent/pulls -f title='Step 3a: backtest math pinned to hand-worked values' -f head=step-3a-backtests -f base=main -F draft=true -f body=…`. The body states what's proven, the test counts, that the PR also carries the spec and plan, and the QA result. Dispatch `Platform checks` on the branch: `gh api -X POST repos/frost9223/coinbase-paper-agent/actions/workflows/platform-tests.yml/dispatches -f ref=step-3a-backtests`.
- [ ] **Step 3:** Run the full QA command. Expected: all PASS, with the SQLite and PostgreSQL counts each 3 higher than baseline.

---

## Slice 3b — Risk controls (branch `step-3b-risk-controls` from `step-3a-backtests`)

### Task 3: Browser exit-rule boundaries and precedence

**Files:**
- Create: `tests/risk_boundaries.mjs`
- Modify: `tests/paper_regression.mjs` (append `import './risk_boundaries.mjs';`)

**Interfaces:**
- Consumes: `newPortfolio`, `applySignal`, `applyManualTrade` from `static/paper.js`; `placeLimitOrder` from `static/limit-orders.js`; `strategyEntryBlock` from `static/positions.js`. Candles are `{end, price, side}`. Entry is a manual BUY of $100 at price 100 at `end` 60, as `entered()` does in `paper_regression.mjs`.

- [ ] **Step 1: Write the tests** (after entry at 100, `t` = 120 unless stated). Each test asserts the last trade's `source`, or that no new trade was added:
  - `stop loss fires at exactly -5%`: `{stopLoss: 5}`, close 95, gives `"Stop loss"`. `stop loss holds just above`: close 95.01, no new trade.
  - `take profit fires at exactly +10%`: `{takeProfit: 10}`, close 110, gives `"Take profit"`. Close 109.99, no trade.
  - `trailing stop fires at exactly 3% under the peak`: `{trailingStop: 3}`, closes 110 at `t` 120, then 106.7 at `t` 180, gives `"Trailing stop"`. 106.71 at 180, no trade.
  - `stop loss beats take profit and limit on the same candle`: `{stopLoss: 5, takeProfit: 1}` with a pending SELL limit at 90 (placed at 60). Close 95 gives `"Stop loss"` and no pending limit order.
  - `limit order beats strategy signal`: no exit rules, pending SELL limit 100 at 100%, candle `{end:120, price:101, side:'SELL'}`, gives `"Limit order"`, exactly one SELL.
  - `max loss blocks strategy buy at exactly the limit`: flat portfolio with `cash` 900 and `exitRules {maxLossPercent: 10}`. `strategyEntryBlock(p, {end:120, price:100, side:'BUY'}, 1000)` is truthy. With `cash` 900.01 it's `undefined`.
  - `cooldown boundary`: flat after a SELL at `end` 600, `{cooldownMinutes: 5}`. A BUY candle at `end` 840 is blocked with the message containing `"1 minute remaining"`. At `end` 900 it's `undefined`.
- [ ] **Step 2: Run** `node --experimental-default-type=module --test tests/paper_regression.mjs 2>&1 | grep -E "^# (pass|fail)"`. Expected: `# fail 0`, and pass is baseline + 12.
- [ ] **Step 3: Mutation check** — set the stop test's close to 95.02 expecting `"Stop loss"`, see it FAIL, then restore.
- [ ] **Step 4: Commit** `Pin browser exit-rule thresholds and precedence`.

### Task 4: Server exit-rule boundaries

**Files:** Modify `tests/test_backtest_math.py`.

**Interfaces:** Consumes `run_case` from Task 1. Uses the base path with the entry filled at open 100 at offset 300: `t` 0–540 step 60, `open` `[100,100,100,100,100,100,…]`, closes `[100,100,100,100,110, X, Y, …]`. Build these inline from a helper `exit_bars(closes_after_entry, opens_after_entry=None)`, where offsets 0–240 are the `crossover_loss` warm-up (closes `100,100,100,100,110`, opens 100) and the entry fills at open 100 at offset 300.

- [ ] **Step 1: Write `ServerExitBoundaries`** — for each rule, a close exactly at the threshold produces a SELL fill whose `reason` is the rule, filled at the next candle's open. A close 0.01 past the threshold on the safe side produces no rule-driven fill. Choose later closes that keep the SMA(2) above SMA(3), so no crossover SELL interferes (e.g. closes after entry `[95, 130, 140, 150]` for the stop: the stop fires on 95 at offset 300; the crossover stays BUY-side). Cases: stop 5 → close 95 vs 95.01; take profit 10 → 110 vs 109.99; trailing 3 → peak 110 then 106.7 vs 106.71; max loss 10 → after a round trip leaving cash ≤ 900 the next BUY signal is skipped (assert `buys` stays 1); cooldown 5 → the BUY signal at fill-time + 4 min is skipped, and the one at + 5 min fills.
- [ ] **Step 2: Run** `python -m unittest tests.test_backtest_math -v`. Expected `OK`.
- [ ] **Step 3: Mutation check** — set stop to 4.99 in the at-threshold case, see FAIL (no stop fill), then restore.
- [ ] **Step 4: Commit** `Pin server exit-rule thresholds`.

### Task 5: Both engines trigger on the same candle for the same reason

**Files:**
- Create: `tests/fixtures/exit_paths.json`
- Modify: `tests/risk_boundaries.mjs`, `tests/test_backtest_math.py`

**Interfaces:** Fixture shape `{name: {rules: {stopLoss|takeProfit|trailingStop: number}, closes_after_entry: [numbers], expect: {trigger_index: int|null, reason: string|null}}}`. `trigger_index` is the 0-based index into `closes_after_entry` of the close that triggers the exit. Browser: the SELL trade's `end` corresponds to that index. Server: the fill lands on the next candle, so `fill_offset - 60` corresponds to that index.

- [ ] **Step 1:** Write 5 paths. Each was hand-checked so that the server's SMA(2) stays above SMA(3) on every close **before** the trigger, given the Task 4 warm-up (closes `100,100,100,100,110`, entry fill at open 100 at offset 300):
  - `stop_on_third`: `{stopLoss: 5}`, `[112, 114, 94.9, 120]` → index 2, `"Stop loss"`.
  - `take_profit_first`: `{takeProfit: 8}`, `[108, 90]` → index 0, `"Take profit"`.
  - `trailing_after_run`: `{trailingStop: 4}`, `[112, 116, 120, 115.2, 100]` → index 3, `"Trailing stop"` (120 × 0.96 = 115.2).
  - `never_triggers`: `{stopLoss: 10}`, `[112, 114, 116]` → `null`.
  - `stop_wins_tie`: `{stopLoss: 5, trailingStop: 1}`, `[95]` → index 0, `"Stop loss"`.

  Server bars: the warm-up (offsets 0–240), then candle k at offset 300 + 60k with close `closes_after_entry[k]`. Candle 0 is the entry candle with open 100. Every later open equals the previous close. A crossover SELL on the trigger candle itself is fine, because the rule's reason takes precedence. The server's trigger is the first SELL fill whose reason isn't `"Crossover"`, and its index is `(fill_offset - 60 - 300) / 60`. In the browser, the entry is a manual BUY at 100 with `end` 300, and close k has `end` 360 + 60k with side `HOLD`. If a server run produces a `"Crossover"` SELL **before** the trigger, the path is wrong, not the code: ledger a ruling and adjust that path's pre-trigger closes, keeping `expect`.
- [ ] **Step 2:** The Node test `exit paths agree with the shared fixture` and the Python test `test_exit_paths_agree_with_shared_fixture` each assert `expect` for all 5 paths.
- [ ] **Step 3: Run** both suites. Expected: `# fail 0` and `OK`. Mutation check: set `stop_on_third` to index 3 and see both suites FAIL, then restore.
- [ ] **Step 4: Commit** `Check that both engines exit on the same candle for the same reason`. Push `step-3b-risk-controls`, open a draft PR based on `step-3a-backtests`, dispatch `Platform checks`, and run the full QA command (all PASS).

---

## Slice 3c — Exports (branch `step-3c-exports` from `step-3b-risk-controls`)

### Task 6: Browser exports reconcile and backups round-trip

**Files:**
- Create: `tests/export_reconcile.mjs`
- Modify: `tests/paper_regression.mjs` (import it)

**Interfaces:** Consumes `tradeAnalytics`, `tradesCsv`, `roundTripsCsv`, `equityCsv` (`static/portfolio-view.js`); `validateBackup` (`static/portfolio-backup.js`); `positionProfitLoss` (`static/positions.js`). CSV parsing: split on `\r\n`, drop the header, and parse quoted cells (`"…"` with `""` escapes).

- [ ] **Step 1: Write the tests** on a scripted portfolio. The rules are `{stopLoss: 5, takeProfit: 20, trailingStop: 3, maxLossPercent: 10, cooldownMinutes: 5, strategyBuySize: 25, fastPeriod: 5, slowPeriod: 20, strategyEnabled: true}`. Strategy BUY at 100 (`t` 60), manual SELL 25% at 102 (`t` 120), strategy SELL at 104 (`t` 180), strategy BUY at 98 (`t` 600), HOLD mark at 99 (`t` 660), then a pending SELL limit at 110 for 50%.
  - `trades CSV net cash change sums to cash moved`: the sum of column 9 equals `p.cash - 1000` within 1e-9.
  - `closed positions CSV matches analytics`: there is one row. Column 5 equals `tradeAnalytics(p.trades).net` within 1e-9.
  - `equity CSV ends at the displayed equity`: the last row's column 3 equals `positionProfitLoss(p, 99, 1000).equity` within 1e-9.
  - `fees column sums to analytics fees`: the sum of column 8 equals `tradeAnalytics(p.trades).fees` within 1e-9.
  - `backup round-trips every saved field`: build `{format: 'coinbase-paper-portfolios', version: 1, exportedAt: new Date().toISOString(), portfolios: {'BTC-USD': p, 'ETH-USD': null}}`, pass it through `JSON.parse(JSON.stringify(…))` and `validateBackup`, and `assert.deepEqual` the result with the original.
  - `old backup without newer fields restores` (Review Focus 3): a portfolio of only `{cash, units, last, trades}` (from `newPortfolio()` plus one BUY) validates.
  - `every CSV neutralizes formula text`: a trade with `source: '=HYPERLINK("x")'` comes out as a cell beginning `"'=` in `tradesCsv`, and in `roundTripsCsv` for both the entry and exit source columns.
- [ ] **Step 2: Run** the paper suite. Expected `# fail 0`. Mutation check: change the trades-sum assertion's tolerance check to require `+ 0.01`, see it FAIL, then restore.
- [ ] **Step 3: Commit** `Reconcile every paper export with the figures it came from`.

### Task 7: Backtest fills CSV matches the simulation

**Files:** Modify `tests/test_backtest_math.py`.

- [ ] **Step 1:** `test_fills_csv_matches_simulation`: for `win_loss_with_gap`, base64-decode `fills_csv(result["fills"], "BTC-USD", 60, 2, 3, Decimal(0))` and parse it with `csv.reader`. Assert the header row is exactly the 10 column names in `backtest.fills_csv`. There should be 4 data rows, whose `side`, `reason` and `Decimal(price_usd)` match the fixture fills, and whose `Decimal(units)` equals each fill's units exactly. `candle_minutes` should be `"1"`, and `fast_sma_period`/`slow_sma_period` should be `"2"`/`"3"`.
- [ ] **Step 2: Run**, then **mutation check** (expect 5 rows, see FAIL, restore), then **commit** `Pin the backtest fills CSV to the simulation`. Push, open a draft PR based on `step-3b-risk-controls`, dispatch checks, and run the full QA (all PASS).

---

## Slice 3d — AI analytics (branch `step-3d-ai` from `step-3c-exports`)

### Task 8: Every AI gate, the payload and the fallbacks

**Files:** Create `tests/test_ai_gates.py`.

**Interfaces:** Consumes `PlatformCase` (`self.c`, `self.preview()` for a Premium session, `self.csrf(path)`), `northsignal.analytics.SAMPLE_END`, `northsignal.analytics.snapshot`. Always patch `northsignal.ai.requests.post`. Post to `/analytics/explain` with form `{csrf, source: "sample", end: SAMPLE_END}` (plus `product`, `window` where noted). A "completed" response is `{"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": T}]}]}`.

- [ ] **Step 1: Write `AiGateTests(PlatformCase)`**, where every test also asserts how many times the provider was called:
  - `test_not_premium_is_refused_without_call`: register only (no `preview()`), with AI configured. The status is 403 and there are 0 calls.
  - `test_each_missing_setting_keeps_ai_offline`: three subtests that clear one of `AI_ENABLED`, `OPENAI_KEY` or `OPENAI_MODEL`. Each gives 503 with 0 calls.
  - `test_payload_matches_shown_metrics`: for `product` ETH-USD and `window` 240, compute `snapshot("sample", "ETH-USD", 240, SAMPLE_END)`. The JSON-decoded `input` must have `change_pct`, `drawdown_pct` and `volatility_pct` equal to `round(float(report[k]), 4)`, and `count` 240. The page must show the narrative text.
  - `test_per_account_daily_limit_is_five`: 5 posts give 200, the 6th gives 429, and there are exactly 5 calls.
  - `test_incomplete_and_empty_answers_fall_back`: two subtests. `{"status": "incomplete"}` and `{"status": "completed", "output": []}` each give 503, with the page containing `"Your metrics are available below."`.
  - `test_long_answer_is_capped` (Review Focus 5): the text is `"x" * 5000`. The status is 200, and the rendered page contains `"x" * 2400` but not `"x" * 2401`.
- [ ] **Step 2: Run** `python -m unittest tests.test_ai_gates -v`. Expected `OK`, 6 tests. Mutation check: set the limit expectation to 6, see FAIL, then restore.
- [ ] **Step 3: Commit** `Pin every AI gate, the provider payload and the fallbacks`. Push, open a draft PR based on `step-3c-exports`, dispatch checks, and run the full QA (all PASS).

---

## Slice 3e — Portfolio sync (branch `step-3e-sync` from `step-3d-ai`)

### Task 9: Supabase access rules on a real PostgreSQL

**Files:**
- Create: `tests/test_supabase_policies.py`

**Interfaces:** Reads `supabase/migrations/20261123002147_add_paper_portfolios.sql` verbatim. Runs only when `NORTH_TEST_PG_URL` is set, which matches the existing PostgreSQL-only tests' skip, so it runs in the PostgreSQL stage.

- [ ] **Step 1: Write `SupabasePolicyTests(unittest.TestCase)`.** `setUpClass` connects with `NORTH_TEST_PG_URL`. It creates a throwaway database `north_policy_<uuid hex>` (`AUTOCOMMIT`), and `tearDownClass` drops it. If the connecting role lacks `CREATEDB`/`CREATEROLE`, it **fails** with a clear message rather than skipping. Inside that database it creates roles `anon` and `authenticated` (`NOLOGIN`, `IF NOT EXISTS` via a `DO` block, because roles are cluster-wide), and grants both to the test role. It creates `schema auth`, `auth.users (id uuid primary key)` and `auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$`. It grants usage on schema auth and execute on `auth.uid()` to both roles, then executes the migration file. Users A and B are fixed UUIDs inserted into `auth.users`. A helper `as_user(conn, uid)` runs `set local role authenticated; select set_config('request.jwt.claim.sub', uid, true)` inside a transaction. A helper `as_anon` uses `set local role anon`.
  - `test_user_writes_and_reads_only_own_row`: A inserts `{"BTC-USD": {}}` and selects 1 row. B selects 0 rows.
  - `test_cannot_insert_for_someone_else`: A inserting `user_id = B` raises an RLS violation (`psycopg.errors.InsufficientPrivilege`, or a `new row violates row-level security` message).
  - `test_cannot_update_someone_elses_row`: with B's row present, A runs `update … set portfolios = '{}' where user_id = B`, which affects 0 rows.
  - `test_user_id_cannot_change`: A runs `update … set user_id = B`, which raises `InsufficientPrivilege` (no column grant).
  - `test_anon_has_no_access`: select raises `InsufficientPrivilege`.
  - `test_delete_is_not_granted`: A deleting their own row raises `InsufficientPrivilege`.
  - `test_unsupported_pair_is_rejected`: inserting `{"SOL-USD": {}}` raises `CheckViolation`.
  - `test_stale_revision_save_changes_nothing` (Review Focus 4): A's row is at revision 2. `update … set portfolios = X, revision = 2 where user_id = A and revision = 1` affects 0 rows, and the stored portfolios are unchanged.
- [ ] **Step 2: Run** `NORTH_TEST_PG_URL=postgresql+psycopg://north_test:disposable_test_password@127.0.0.1:5432/north_test /home/claude/qa-venv/bin/python -m unittest tests.test_supabase_policies -v`. Expected `OK`, 8 tests. Without the variable they're skipped, and the full QA run reports them under PostgreSQL. Mutation check: comment out the `read_own_paper_portfolio` policy in the in-test copy and see the read test FAIL, then restore.
- [ ] **Step 3: Commit** `Prove the Supabase portfolio access rules on a real PostgreSQL`.

### Task 10: Hosted policy drift check (read-only)

**Files:** Create `docs/step-3e-sync.md`.

- [ ] **Step 1:** Write the three catalog queries into the doc, under the heading "Drift check queries (read-only)". They are: `pg_policies` for `public.paper_portfolios` (`policyname, cmd, roles, qual, with_check`); `information_schema.column_privileges` and `table_privileges` for that table and the grantees `anon`, `authenticated`, `public`; and `pg_get_constraintdef` for its constraints plus `relrowsecurity`.
- [ ] **Step 2:** Run each query through the Supabase connector (`execute_sql`, project `pdxcigtypxjrkkhwnirx`). Run each query exactly as written and nothing else. Record the outputs in the doc beside the migration's expected values, and conclude `no drift`, or list each difference. Any drift is reported to the owner and **not fixed** (spec non-goal). Drift that would expose another user's row is a STOP under pacing.
- [ ] **Step 3: Commit** `Record the hosted portfolio policy drift check`.

### Task 11: Close-out

**Files:** Modify `AGENTS.md`, `README.md`.

- [ ] **Step 1:** AGENTS.md: mark slices 3a–3e built (draft PRs, numbers), the drift result, and the final QA counts. README: replace the line-138 note "it does not validate hosted Supabase policies" with what's now proven (local policy tests, plus the dated hosted read-only drift check), and update the paper regression count.
- [ ] **Step 2:** Roadmap artifact `bade38e0-8775-4b12-92eb-e4820be7f61c`: read it. If its step 2/3 status text is editable through `edit_version` (plain text in the page), update step 2 to Done (Apple awaiting owner approval) and step 3 to In progress. If the text is only inside the compressed bundle, don't touch it. Ledger a ruling, and list the exact status changes for the owner.
- [ ] **Step 3:** Commit `Close out step 3 validation`. Push `step-3e-sync`, open a draft PR based on `step-3d-ai`, dispatch checks, and run the full QA command. Expected: all stages PASS. The final counts are the ones recorded in the ledger.
