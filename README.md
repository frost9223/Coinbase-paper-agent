# North Signal AI Analytics

A Flask research workspace built on the existing Coinbase paper simulator. The founding plan is Free at $0 and Premium at a configurable $12.99 per month. North Signal AI Analytics is a provisional product name. All trading results on the site are simulated.

## Run the development version

Use Python 3.11 or newer and SQLite 3.35 or newer. From the project directory run the following commands.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-render.txt
python localdev.py
```

Open **http://127.0.0.1:5000**. In Codespaces, open port 5000 from the Ports tab using **Private** visibility. The launcher creates and migrates a local development database, binds to loopback and disables provider calls for billing and AI. Session signing uses a fresh random key at startup, so restarting signs out local users. Accounts persist in `instance/development.sqlite3`.

To try the full research flow, register a disposable local account. With the server running, grant the account 24 hours of development access from a second terminal.

```sh
.venv/bin/python localdev.py --preview researcher@example.invalid
```

Replace the example email with the local account you created. Reopen AI Analytics or Strategy Lab and select **Coinbase history**. The preview command targets only the development SQLite database. The synthetic demo runs offline. Historical Coinbase reports and paper fills need a connection to Coinbase's public market data.

### Try email verification and recovery locally

Register, then open the newest `.eml` file in `instance/mailbox/` using your editor. Enter its code on **Account → Verify email**. To reset a password, select **Forgot your password?** on the sign-in page and use the separate recovery code from that same local inbox. Local development writes messages to disk and does not contact a mail provider. Keep those files private. Restarting the local server invalidates outstanding codes and sessions.

## Website map

The table describes standard mode. To preview the site without Coinbase paper data, run `NORTH_SAMPLE_ONLY=1 python localdev.py`. This keeps synthetic research and sign-in available while pausing the simulator, market feeds, historical reports, backtests and checkout. Use `NORTH_BETA_INVITE_ONLY=1` to require a verified invitation when data resumes. Turning both switches off restores public paper feeds. See [sample-only mode and rollback](docs/step-4-commercial-readiness.md#sample-only-mode-while-permission-is-pending).

| Path | Purpose | Access |
| --- | --- | --- |
| `/` | Product demonstration, plan comparison and FAQ | Public |
| `/paper` | Original paper portfolios, manual fills, strategy controls, limits, exits and backups | Public |
| `/backtest` | Original configurable historical backtest and fills CSV | Public |
| `/analytics` | One-minute return volatility, close-to-close price change, peak-to-trough drawdown, candle coverage and chart | Public synthetic demo, Premium Coinbase history |
| `/strategy-lab` | SMA 5/20, 8/30, 12/40 and buy-and-hold over the same window | Public synthetic demo, Premium Coinbase history |
| `/pricing` | Free and Premium plans, plan comparison, pricing questions, optional test checkout and the early-access list | Public |
| `/terms`, `/privacy` | Terms of Use and Privacy Policy | Public |
| `/feedback` | Tester feedback form, saved to Supabase | Public |
| `/waitlist` | Early-access sign-up (POST from the home and pricing pages), saved to Supabase | Public |
| `/robots.txt` | Keeps crawlers off the price feeds; every page also sends `noindex` during the private beta | Public |
| `/register`, `/login`, `/account` | Email/password authentication and subscription access | Accounts require a signing key and migrated database |
| `/forgot-password`, `/reset-password` | Request and redeem an emailed recovery code | Requires configured account email |
| `/health` | Original web-service health check | Public |

**Existing portfolios.** The previous root dashboard is at `/paper`. Keep the same browser and exact site origin to access its IndexedDB database `coinbase-paper`, version 1, object store `portfolios`. The simulator also supports optional Supabase cloud storage. This is not yet unified with platform accounts; do not treat the two sign-ins as one identity. To move to a new domain or device, export the JSON backup on the original site and use the simulator's review-and-replace flow on the new one.

## Early access, feedback and legal pages

Every page except the owner-only live pages shows a **Paper trading only — not financial advice** notice and links to `/terms`, `/privacy` and `/feedback`. The effective date of both legal pages is `LEGAL_EFFECTIVE` in `northsignal/research.py`; change it with any material edit. The pages are plain-language drafts: have them reviewed before selling subscriptions.

`northsignal/intake.py` saves early-access sign-ups and tester feedback to Supabase. Both forms post to this server, which checks the fields, ignores posts from other sites, catches bots with a hidden field, allows five submissions per client address per form every ten minutes, and sends one insert to `SUPABASE_URL/rest/v1/...` with `SUPABASE_PUBLISHABLE_KEY` (the same two settings `/paper` uses). Neither form reads the session or the account database. A repeat sign-up gets the same answer as a new one, so the form never reveals who is on the list. Without the two settings, or during a Supabase outage, the forms say they are offline and the feedback form keeps the message for another try.

Apply `supabase/migrations/20261201235000_add_waitlist_and_feedback.sql` to the Supabase project once. It adds `public.waitlist` and `public.feedback`. The publishable key can insert rows with the form's own columns and nothing else: it can't read, change or delete them, and a trigger refuses more than 20 new rows a minute per table (PostgREST answers HTTP 429). `tests/test_supabase_intake_policies.py` proves these rules on a disposable PostgreSQL. Read the rows in the Supabase dashboard under **Table Editor**.

Pages send `X-Robots-Tag: noindex, nofollow` and a matching meta tag, so the private beta stays out of search results while still giving link previews (description, Open Graph tags and `static/og-card.png`). Remove `ROBOTS` in `northsignal/__init__.py` and the meta tag in `templates/_head.html` when the site is ready to be indexed.

## Research and accounts

`northsignal/analytics.py` reads the original public-candle loader and calls `backtest.simulate` for every strategy. Strategy Lab uses a $1,000 simulated account, a $100 fee-inclusive entry budget, a 0.6% fee per side, zero slippage and a shared 40-candle warm-up. Available candles and UTC time bounds appear on every report. Drawdown on the Analytics page refers to the instrument's price. In Strategy Lab it refers to each simulated portfolio's equity. Volatility uses only consecutive one-minute returns. Missing data and upstream failures appear in the workspace. Sample candles are deterministic and explicitly labeled synthetic.

`northsignal/auth.py` handles password hashing, signed HTTP-only cookies, CSRF tokens and database-backed throttling. The server checks Premium access on each restricted request. The account database stores password hashes, an account email, entitlement expiry, sandbox billing IDs and limited operational counters. The CLI trading journal, browser portfolios and optional Supabase portfolios remain separate from the platform account identity. The web service needs no private Coinbase credentials.

`northsignal/db.py` uses SQLAlchemy Core. Alembic tracks schema revisions in `migrations/versions`. For a configured SQLite or PostgreSQL database, apply migrations once before serving accounts.

```sh
python -m flask --app web db-upgrade
```

For a hosted development service, supply a stable random `NORTH_SESSION_SECRET` of at least 32 characters and a persistent `DATABASE_URL` through the server's secret store. PostgreSQL URLs beginning with `postgres://` or `postgresql://` use the psycopg driver. The database should use UTF-8. Use HTTPS for hosted accounts. `NORTH_LOCAL_HTTP=1` is the loopback-only development cookie override. Without a signing key the public site and paper trading still work, and registration is offline. See `.env.example` for server environment names. Gunicorn reads the process environment. The example file itself is not loaded.

## Account email and migration

Revision `0002_account_mail` preserves existing passwords, subscription IDs, entitlements and browser portfolios. Existing emails begin unverified. Existing members can sign in, verify from Account and manage an existing subscription. Starting a new test checkout requires a verified email. A password reset proves ownership of the inbox, sets the new password, retires all prior codes for that account and expires earlier sign-ins. Sign in again after resetting.

Verification codes expire after 24 hours. Recovery codes expire after 20 minutes. Each code works for one account and purpose. The web application accepts codes in POST bodies. The mail table stores job IDs and expiry information. A stable server signing secret derives the delivery code. Keep the same secret on the web and mail worker processes. Rotate the secret only when you intend to invalidate existing sign-ins and codes.

For an approved hosted email test, set `NORTH_MAIL_MODE=smtp`, `NORTH_MAIL_FROM`, `NORTH_SMTP_HOST`, `NORTH_SMTP_PORT`, and `NORTH_SMTP_SECURITY` in the hosting environment. Use `starttls` on the provider's submission port or `ssl` for implicit TLS. Supply `NORTH_SMTP_USERNAME` and `NORTH_SMTP_PASSWORD` in the provider secret store if the relay requires authentication. Both transports verify certificates. Run the worker with the same account database and signing secret as the web service.

```sh
python -m flask --app web deliver-account-mail --watch
```

A one-shot invocation without `--watch` processes up to 20 eligible messages. The worker retries temporary delivery failures after two minutes while a code is valid. If a delivery acknowledgment is lost, a retry may deliver the same code twice. Codes and recipient addresses are excluded from worker failure logs. Create and run a hosted worker only after approving its provider, cost and credentials.

### Optional MailerSend HTTPS account mail

Run `python tests/mailersend_trial.py` for the [offline Sandbox rehearsal](docs/mailersend-sandbox.md).
It uses a disposable local database and simulated requests. It accepts no arguments or credentials.
MailerSend Sandbox can send real messages. Obtain separate approval before provider setup or delivery.

For an explicitly approved provider test, use `NORTH_MAIL_MODE=mailersend`, `NORTH_MAIL_FROM` (a sender on the provider-approved domain) and `MAILERSEND_API_TOKEN` (send-email permission, supplied directly through the authorized secret store). Keep the default `off` until approval. Codespaces secrets do not automatically transfer to Render. Never paste tokens into source, logs or the UI. SMTP and local mailbox modes remain available; the API mode does not use SMTP settings.

The worker posts one plaintext account message to the fixed MailerSend HTTPS endpoint with TLS verification, a bounded timeout and redirects disabled. HTTP 202 with a nonempty message ID means the provider accepted the request, not that the recipient received it. A 202 without a message ID (for example, a suppressed recipient) or a network/HTTP failure leaves the job eligible for the existing retry policy. A paused message with an ID is already queued and is not resubmitted. The same code is reused on retry. No provider response body, token, recipient or code is emitted by the failure logger. Do not enable HTTP wire/debug logging in hosted environments.

Before hosted testing, verify a persistent migrated account database, a stable shared signing key, approved recipient/sender restrictions and a supported worker execution method on the existing plan. Both web and worker must share the same database and signing key. No new worker, database, plan upgrade or production configuration is authorized by this change. An API test accepting a message must be followed by confirmation of actual inbox delivery and account verification/reset; do not treat a provider acknowledgment or mocked tests as live acceptance.

## Private account storage (Phase 2D)

The optional `north_signal` PostgreSQL schema uses separate runtime and migration roles, verified TLS and a fail-closed database boundary. It is disabled by default. See [private storage proposal and runbook](docs/phase-2d-private-storage.md) for provisioning, backup, migration and rollback gates. No hosted schema changes are included in deployment.

## Staged Supabase identity bridge (Phase 2C)

The optional bridge links an existing verified North Signal account to its verified Supabase identity through explicit password proof. It does not merge account records or automatically link by email. Both identity/Apple flags default off. See [Phase 2C identity design](docs/phase-2c-identity.md) for security boundaries, the unapplied additive migration, limited session behavior, Apple preparation and required acceptance gates. Do not enable it in hosted production until the remaining identity and database gates are met. The Apple switch is built and off; [Phase 3D Apple Sign In](docs/phase-3d-apple.md) has the hidden-email rules and the owner setup runbook (Apple Developer membership, Supabase provider, mail-sender registration, six-monthly secret rotation).

## Subscription and AI integrations

The planned private beta is free and invitation-only. Keep checkout disabled. See [invitation management and rollout](docs/invitation-only-beta.md) for the two access switches, verification requirements, migration 0004, single-use codes and revocation. See [Step 4 commercial readiness](docs/step-4-commercial-readiness.md) for the market-data review, access controls and deferred Stripe checks.

**Stripe sandbox.** `northsignal/billing.py` implements hosted subscription Checkout, the customer portal and a signed webhook endpoint. Real charges are disabled in this build. For an approved sandbox integration test, configure `NORTH_STRIPE_TEST=1`, the test secret key, the endpoint signing secret, a test monthly USD Price, and the canonical public origin. Set `PREMIUM_MONTHLY_CENTS` to the Price's unit amount. Checkout verifies the currency, amount, monthly interval and test mode server-side. Configure a sandbox portal that supports cancellation. The account page links to the portal after the first checkout.

Register `POST /billing/webhook` in the test environment for `checkout.session.completed` and `customer.subscription.created`, `updated` and `deleted`. Subscription events trigger a fresh provider lookup. A redirect after checkout grants no entitlement. Replayed events are deduplicated and an active or trialing matching subscription grants access only through its current period. Canceled, past-due and unpaid subscriptions grant no access in this development policy. When changing the founding price, keep older qualifying test Price IDs in `STRIPE_TEST_PREVIOUS_PRICE_IDS` (comma-separated) and set the new checkout price separately. Existing subscriptions keep their contracted test price.

**OpenAI.** `northsignal/ai.py` can explain synthetic reports. The web route and the provider adapter reject Coinbase-derived input before an OpenAI request. Only the selected synthetic instrument, time window, coverage and computed statistics go to the Responses API. Enable it only after approving provider usage and configuring `NORTH_AI_ENABLED=1`, `OPENAI_API_KEY`, and `OPENAI_MODEL`. A signed-in Premium user must choose **Generate AI explanation**. Limits are five attempts per account and fifty across the site per UTC day, with 350 maximum output tokens per request. Failed calls count toward the cap. Raw trade history, user email, browser portfolio data and payment IDs are excluded. Quantitative reports remain available on provider errors.

## Verification

Use the project's Python virtual environment, a current Node.js 22 or 24 LTS
release, and OpenSSL. Install the test dependencies and Chromium, then run local QA.

```sh
python -m pip install -r requirements-render.txt playwright aiosmtpd==1.4.6
python -m playwright install chromium
python tests/run_local_qa.py
```

The runner uses temporary test data and a disposable browser profile. It leaves
provider credentials out of the test environment. If a compatible Chromium is
already installed, skip the Chromium install and run
`python tests/run_local_qa.py --browser-executable /path/to/chromium`.

With the default command, exit code `2` means all selected stages passed and
PostgreSQL was skipped. To include PostgreSQL, start a disposable PostgreSQL 16
instance bound only to `127.0.0.1:5432` with the database and test credentials
from Platform checks, then run `python tests/run_local_qa.py --postgres`.
Exit code `0` means all stages passed. Exit code `1` means a stage failed or
was blocked. [Platform checks fixture](.github/workflows/platform-tests.yml)

To run a check on its own, choose the relevant command.

```sh
node --test tests/paper_regression.mjs
python -m unittest discover -s tests -v
python tests/browser_smoke.py
python tests/smtp_smoke.py
```

The Platform checks workflow runs the paper-engine tests on both Node.js 22 and 24. The Python suite creates temporary SQLite databases. With `NORTH_TEST_PG_URL` pointing at a disposable loopback PostgreSQL instance, the same checks run in isolated per-test schemas. They cover migrations, calculations, comparable strategy results, paid-feature access, password/session handling, CSRF, concurrent quotas, checkout validation, signed Stripe events, retries, revocation and AI failure handling. Additional checks cover the populated account migration, single-use codes, recovery responses, worker retries, concurrent redemption and old-session invalidation. Provider tests use fixtures. The included GitHub Actions workflow runs database and browser checks on manual dispatch only during Phase 1, after confirming available included minutes and no charges.

Set `BROWSER_EXECUTABLE` to use an existing compatible Chromium binary. To verify an upgrade, set `NORTH_LEGACY_PROJECT` to an unpacked copy of the original repository revision. The test first creates a portfolio in the original app, then switches the same origin to this build, compares exports, exercises fills and settings, and restores the original JSON. It also registers and verifies a test account, resets its password through the local inbox, checks an old browser session, and tests report controls and layout at 320, 390 and 1440 pixels.

The [SMTP smoke test](tests/smtp_smoke.py) runs a temporary loopback relay with a disposable certificate.
It checks STARTTLS and implicit TLS. With sample-only and invitation-only modes both enabled, a separate
`deliver-account-mail --watch` process delivers verification and password reset messages over STARTTLS.
The web app must accept both codes and invalidate the old session. The test uses temporary SQLite storage
and synthetic accounts. It never contacts an email provider.

For an authorized guest check, set `SITE` to the site origin. Run `python tests/live_smoke.py "$SITE" --sample-only` for the eight checks when the simulator is paused, or omit the flag for the standard 12-step paper flow. The **Live paper-flow check** workflow has an equivalent **Expect sample-only mode** checkbox. Add `--invite-only` when invitations are enabled, including alongside `--sample-only` during the pause. Both invitation modes run nine guest checks. Selecting the expected mode does not change the site.

Before enabling invitations, add `--account-email offline` to the sample-only check to verify
the intended pause in recovery email. Use `--account-email available` to check the forms after
approved configuration. Both options run nine checks without requesting a code.
See the [guest check instructions](docs/invitation-only-beta.md#check-account-email-before-enabling-invitations).

## Release boundary

The existing Render build command, Gunicorn target and health path are listed below. Apply migrations to an approved persistent account database before enabling hosted signups. The web process does not apply production migrations on startup. Before selling access, the remaining work includes provider-backed Stripe, SMTP and OpenAI acceptance, written market-data rights for the intended audience, customer terms, and an explicitly approved production billing implementation and deployment. Live trading stays outside the product: the owner's terminal program and the owner-only `/live-trade` page are both off by default.

### Commercial market-data rights

Coinbase’s Market Data Terms, revised August 7, 2026 and reviewed November 20, 2026, limit standard use to personal or internal research. Sections 2 and 3 cover outside users, the display of derived charts and analytics, and AI uses. The public API’s accessibility grants no separate commercial license. A free simulator displaying Coinbase prices is also relevant to this review. Keep this development version private until written permission covers the specific audience and uses, or use a source licensed for them. The home demo is synthetic. In standard mode the paper simulator, backtester and Coinbase-history reports access Coinbase data. [Coinbase Market Data Terms](https://www.coinbase.com/legal/market_data)

For a licensing inquiry, describe BTC-USD and ETH-USD historical candles, the data shown in the free simulator, derived price and risk metrics in the paid plan, export and retention needs, and any proposed use of AI. Ask which permissions and fees apply to each use. Coinbase lists `marketdata@coinbase.com` for market-data sales. [Coinbase Data Marketplace](https://help.coinbase.com/en/data-marketplace/getting-started/coinbase-data-marketplace)

---


## Integration candidate notes

Private development only. Supabase magic-link callbacks now target `/paper`; update the approved redirect allowlist before provider-backed testing. Legacy in-flight root callbacks are not supported by this candidate; request a new link after configuration. Both identity systems remain separate pending Phase 2. No live payments or AI provider use is authorized. Local development and browser regression runs explicitly disable inherited Supabase configuration. The paper regression suite includes 50 checks, including mocked cloud revision conflicts, backup validation, exit-rule thresholds and export reconciliation. The Supabase portfolio access rules are proven against a disposable PostgreSQL in `tests/test_supabase_policies.py`, and the hosted policies on `frosty-ecosystem` matched the migration in a read-only check on 2026-11-29 (see `docs/step-3e-sync.md`). GitHub Actions are manual-only to avoid unapproved charges.

## Latest simulator and CLI documentation (main baseline)

# Coinbase Advanced Trade agent

Python 3.11 or newer. Run from a terminal in this directory, including a GitHub Codespace. The agent polls Coinbase for recent completed one-minute candles on BTC-USD or ETH-USD. A crossover of the five- and twenty-candle simple moving averages produces a buy or sell signal. This is an example rule with no backtested performance claim.

```text
Coinbase candles → crossover → paper ledger (default)
                            → Coinbase preview → typed approval → order → status lookup
```

## Paper trading

```sh
python agent.py --once
python agent.py --product BTC-USD --usd 10
```

Paper mode starts with $1,000 in simulated cash per pair and keeps one simulated position per pair. It fills at the signal candle close with an assumed 0.6% fee per side. Real prices, fees, partial fills, and execution delays can differ. The first command processes one completed candle and exits. The second watches continuously. Use Ctrl+C to stop, or create a file named `STOP` in the agent directory to stop polling and block any pending approval. Remove that file before restarting.

## Live trading

1. Create a Coinbase App API key with **ECDSA** and View and Trade permissions for the intended Advanced Trade portfolio. Leave Transfer disabled. Download the Coinbase key JSON and store it outside the project with permissions restricted to your user. In a hosted environment, provide the file through your secret store and keep its contents out of logs and commits.
2. Install the official SDK and enable live mode in the terminal.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export COINBASE_KEY_FILE=/absolute/path/to/your/coinbase-key.json
export COINBASE_ENABLE_LIVE=yes
python agent.py --live --product BTC-USD --usd 10
```

3. Review the exact side, base quantity, limit price, estimated fees, warnings, and total returned by Coinbase. Copy the displayed approval phrase to submit that specific order before the next candle closes. Enter anything else to decline.

Each live proposal is a spot immediate-or-cancel limit order, so it can fill partially or expire unfilled. The limit is set within 0.25% of the signal candle close, subject to product increments. Live sizing is capped at $100 in requested reference value per order. Buy size reserves 2% for fees and checks estimated commissions before submission. A sell uses the requested USD amount to calculate a base quantity and can sell from existing holdings in the key's portfolio. The agent has no live position tracker or daily spend limit. Coinbase's acceptance response records the order ID. The follow-up status supplies execution details.

### Live trading page (owner only)

`/live-trade` places live spot market orders from a phone. It shares no key or setting with paper trading or `/live-balances`, and it is a plain 404 unless `NORTH_LIVE_TRADING=on` and its key and password are set on the Render service.

1. Create a separate **ECDSA** key with **Trade** permission and **Transfer** left off, and add the Render service's outbound IP addresses to its allowlist.
2. On Render, set `COINBASE_LIVE_TRADE_API_KEY_NAME`, `COINBASE_LIVE_TRADE_API_PRIVATE_KEY`, `NORTH_LIVE_TRADE_PASSWORD` (16+ characters), your coins in `NORTH_LIVE_TRADE_PRODUCTS` (comma-separated, like `XXX-USD`), `NORTH_LIVE_TRADE_MAX_ORDER_USD` and `NORTH_LIVE_TRADE_MAX_DAY_USD`, then `NORTH_LIVE_TRADING=on`. There are no defaults: a missing or bad value keeps trading off and the page names the setting.
3. Keep the service on one web process (`WEB_CONCURRENCY=1`). With more, the page refuses to trade.

Every order shows Coinbase's preview first and is placed only when you confirm it. A preview works once and expires after two minutes, and orders are placed one at a time. The daily limit counts this page's orders since midnight Chicago time. Setting `NORTH_LIVE_TRADING=off` stops it at once.

## Recovery

Keep `trading.sqlite3` in the same run directory. It stores paper balances and one live submission ID per pair and candle. If submission times out or returns an unknown result, the agent stops issuing orders. Find the order in Coinbase using the logged client order ID and verify its status. With the same key and database, resolve a matching Coinbase order with:

```sh
python agent.py --reconcile ACTUAL_COINBASE_ORDER_ID
```

The reconciliation command performs a read-only Coinbase lookup and updates the local journal only when its client order ID and product match. If Coinbase cannot locate an order, contact Coinbase or establish its final disposition before manually marking the local record resolved. Retain the original journal for review.

## Coinbase references

- [Coinbase App API key authentication](https://docs.cdp.coinbase.com/coinbase-app/authentication-authorization/api-key-authentication)
- [Public product candles](https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/public/get-public-product-candles)
- [Preview Order](https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/orders/preview-orders)
- [Create Order](https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/orders/create-order)
- [Coinbase Advanced Python SDK](https://github.com/coinbase/coinbase-advanced-py)

## Render paper-trading demo

Connect a repository containing these files to a Render **Web Service**, with Python as the runtime. Select **Free** for on-demand testing. Use the following service settings.

- Build command `pip install -r requirements-render.txt`
- Start command `gunicorn --bind 0.0.0.0:$PORT web:app`
- Health check path `/health`
- Optional `NORTH_TRUSTED_PROXY_HOPS` (default `0`, allowed `0` to `3`). Sign-in and identity rate limits use the client address. Behind a reverse proxy that address is the proxy's own, so all visitors can share one limit. Set this to the number of trusted proxies in front of the app only after confirming that the host appends the connecting address to `X-Forwarded-For`; the app then uses the entry that many places from the end, because earlier entries are client-supplied. Leave it at `0` otherwise, which ignores the header.

The browser demo starts with $1,000 in simulated cash per pair. Each click evaluates the latest completed candle using public Coinbase data, a $10 paper buy size, and an assumed 0.6% fee. Repeating a candle leaves the ledger unchanged. Guest balances and trades stay in this browser across reloads. The page shows the latest 20 simulated trades for the chosen pair. Enter a USD amount (default $10) and use Paper Buy to open a simulated position or Paper Sell to close 25%, 50%, 75%, or 100% of the position at the latest completed candle, independently of the strategy signal. Each pair supports one open position. Strategy-driven buys use $10 by default. Change the amount per pair in Paper strategy settings. The manual buy amount includes the simulated buy fee. Auto paper checks evaluate the selected pair or both pairs every 30 seconds while the page is visible. This toggle starts off after each reload and does not process missed candles. Total P/L shows current simulated equity minus the starting cash, using the latest candle checked. Clearing site data resets the guest portfolio. No Coinbase API key is required. The existing terminal program provides continuous paper trading and the separately approved live flow.

### Optional email sign-in

Apply the paper portfolio migration in `supabase/migrations` to the Supabase project. Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in Render. Under Supabase Authentication → URL Configuration, set Site URL to the public dashboard URL. Supabase's default mail service supports testing with project team email addresses. Configure custom SMTP before inviting customers.

Open **Sign in to save across devices** and request a link. Open the link in the same browser that requested it. To transfer an existing guest portfolio, download its JSON backup as a guest and restore the file while signed in. Restoring replaces both portfolios for the current account.

Paper exit rules are optional and saved per pair in the browser. Stop loss and take profit use percentage changes from the position's simulated entry price, before fees. On a later checked candle that reaches a saved threshold, the demo closes the full position at that candle's closing price and records the exit reason. Missed candles and intrabar moves are not evaluated.

### Review the simulated results

The dashboard displays recent Coinbase closes, 5- and 20-minute simple moving averages, and why the latest market signal was triggered. The portfolio separates realized P/L from remaining position P/L and charts up to 720 recorded equity points. Unrealized P/L marks the position at the latest checked close before a potential future sell fee. Use the side filter to review fills or download a CSV of all recorded fills for the selected pair.

Historical backtest compares the strategy against buy-and-hold over recent completed one-minute candles. Set a buy budget, add optional stop-loss and take-profit percentages, and review simulated fills. It uses a separate simulated account and does not read or change the saved browser portfolio.

### Position planning and backup

Estimates show paper units, the simulated fee, and order cost or net sale proceeds at the latest checked candle. An actual paper fill may use a newer close. Open positions show the remaining fee-inclusive cost basis and break-even price after the simulated sell fee. Equity ranges filter by the latest recorded timestamp. Drawdown measures the largest peak-to-trough drop among the selected recorded points.

Download a JSON backup of both browser portfolios and their saved settings from Portfolio backup. To move it to another browser, choose the file, review the balances, and select Replace paper portfolios. This replaces the browser's current paper portfolios and turns off auto checks. Keep a backup of the current portfolios before replacing them.

### Strategy controls and trade review

Turn off **Allow strategy buys and sells** for a pair to record signals without taking crossover trades. Manual paper trades and saved exit rules continue to work. A trailing stop compares the latest checked close with the highest checked close since entry. Older open positions start tracking from their saved entry and latest mark. All exits use the checked close, which can differ from the threshold. Manual fills need the latest completed Coinbase candle. Strategy signals need a contiguous 21-candle window.

Use the pair cards to compare the latest saved equity and P/L for both markets. The market chart has selectable ranges and candle inspection. Trade analytics show simulated fees, volume, and results for fully closed positions. Side and source filters narrow the display. CSV export includes all recorded fills for the selected pair.

Historical backtests support 1-, 5-, and 15-minute candles and export their simulated fills. Closed-trade metrics include the simulated fees on both sides.

### Simulated limit orders

You can queue one limit order per pair. A buy uses a dollar amount and a sell uses a percentage of your position. Orders are evaluated against later completed candle closes when you run a paper check. If the close meets the limit, the simulator fills at that closing price with the usual fee. Saved exits take priority over limit orders, and limit orders take priority over crossover trades. Another fill cancels the pending order. You can cancel it from the dashboard, and pending orders travel with JSON backups.

When Coinbase returns the latest completed close but the crossover window is incomplete, paper checks can still evaluate saved exits and pending limit orders. Crossover trades wait for a complete signal. These browser-based checks run only while you check manually or keep auto checks active on the visible page.

Historical backtests support optional slippage in basis points and show each strategy's equity over time. The market chart displays Coinbase volume where available. Trade history supports date filtering and paging.

Queued limit orders can be edited or given a 15-minute, 1-hour, or 4-hour expiration. Saving an edit starts a new order window. If a checked candle closes at or after expiration, the simulator removes the order before it can fill.

The dashboard remembers the selected pair, chart range, and line or candlestick setting in this browser. Auto checks still start off after reload. Expand a trade to see its gross value, fee, and net cash change. These values are also included in the trade CSV. The historical backtest supports custom fast and slow moving-average periods and one-hour candles. Those settings apply only to the backtest.

Use **Check both pairs** to evaluate BTC-USD and ETH-USD once. **Refresh chart** fetches a market snapshot without processing a paper trade. The market panel reports candle coverage and the time of the latest available close.

An optional strategy entry cooldown blocks new crossover buys for the configured number of minutes after a sell. An optional maximum strategy loss blocks crossover buys when a pair is flat and its cash has reached the allowed loss from the initial $1,000. These limits leave simulated manual orders, queued limit orders, and exits available.

The closed-position journal combines partial exits into one completed position. It shows the entry and final exit candle, time held, fee-adjusted result, and final exit reason. Historical backtests can model trailing stops and compare custom settings with the default 5/20 crossover on the same candles and with the same fees, slippage, and exits.

The paper dashboard also supports a fast SMA from 2 to 20 candles and a longer slow SMA up to 50 candles, saved separately for BTC-USD and ETH-USD. Its chart and strategy checks use the same saved periods. Changing periods clears the old signal and keeps the last portfolio mark. Legacy portfolios start at 5/20. The terminal agent retains its original 5/20 strategy.

Auto paper checks show the next scheduled check, the last completed check, and feed errors during the current session. On browsers that support screen wake lock, you can opt in to keeping the screen on while auto checks are active and the page is visible.

Use **Window end (UTC)** to pin a backtest to a historical window. A completed run provides a link that reopens the aligned end time and the same strategy, cost, and exit settings. The link reruns the simulation against Coinbase's historical candles and contains no saved portfolio data.

**Price watch** uses public Coinbase closing prices separately from paper checks. Refresh both pairs once or opt in to a one-minute refresh while the page is visible. In-page price targets are optional and fire once per saved level. Targets are stored in the browser separately from paper trading backups. Saving replaces and rearms them.

From **Paper strategy settings**, open **Backtest saved settings** to prefill a historical replay without starting it. Supported settings include the paper buy amount, both SMA periods, exit rules, entry cooldown, and maximum strategy loss. Historical results depend on the selected candle interval and simulate fills at the next available open. Load the other pair’s settings to preview them in the form, then save to apply them to the selected pair.

**Download equity CSV** exports all retained equity points for the selected pair. **Download closed positions CSV** includes all fully closed positions with partial exits combined.
