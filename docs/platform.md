# Platform operations

[Project overview](../README.md) · [Development setup](development.md) · [Testing](testing.md)

This guide covers the Flask service, its optional integrations, and release requirements. You can use the [synthetic demo](../README.md#run-the-development-version) without configuring any external providers. Keep hosted changes, migrations, and paid services subject to explicit owner approval.

- [Release and data permissions](#release-boundary)
- [Render configuration](#render-paper-trading-demo)
- [Portfolio sign-in](#optional-email-sign-in)
- [Feedback and legal pages](#early-access-feedback-and-legal-pages)
- [Accounts and storage](#accounts-and-storage)
- [Email delivery](#account-email-and-migration)
- [Subscriptions and AI](#subscription-and-ai-integrations)

## Release boundary

See the [Render settings](#render-paper-trading-demo) for the build command, Gunicorn target, and health path. Apply migrations to an approved persistent account database before enabling hosted signups. The web process does not apply production migrations on startup. Before selling access, the remaining work includes provider-backed Stripe, SMTP and OpenAI acceptance, written market-data rights for the intended audience, customer terms, and an explicitly approved production billing implementation and deployment. The separate [owner tools](agent.md#live-trading) are off by default.

### Commercial market-data rights

Coinbase’s Market Data Terms, revised August 7, 2026 and reviewed November 20, 2026, limit standard use to personal or internal research. Sections 2 and 3 cover outside users, the display of derived charts and analytics, and AI uses. The public API’s accessibility grants no separate commercial license. A free simulator displaying Coinbase prices is also relevant to this review. Keep this development version private until written permission covers the specific audience and uses, or use a source licensed for them. The home demo is synthetic. In standard mode the paper simulator, backtester and Coinbase-history reports access Coinbase data. [Coinbase Market Data Terms](https://www.coinbase.com/legal/market_data)

For a licensing inquiry, describe BTC-USD and ETH-USD historical candles, the data shown in the free simulator, derived price and risk metrics in the paid plan, export and retention needs, and any proposed use of AI. Ask which permissions and fees apply to each use. Coinbase lists `marketdata@coinbase.com` for market-data sales. [Coinbase Data Marketplace](https://help.coinbase.com/en/data-marketplace/getting-started/coinbase-data-marketplace)

## Render paper-trading demo

Connect a repository containing these files to a Render **Web Service**, with Python as the runtime. Select **Free** for on-demand testing. Use the following service settings.

- Build command `pip install -r requirements-render.txt`
- Start command `gunicorn --bind 0.0.0.0:$PORT web:app`
- Health check path `/health`
- Optional `NORTH_TRUSTED_PROXY_HOPS` (default `0`, allowed `0` to `3`). Sign-in and identity rate limits use the client address. Behind a reverse proxy that address is the proxy's own, so all visitors can share one limit. Set this to the number of trusted proxies in front of the app only after confirming that the host appends the connecting address to `X-Forwarded-For`; the app then uses the entry that many places from the end, because earlier entries are client-supplied. Leave it at `0` otherwise, which ignores the header.

### Optional email sign-in

Apply the paper portfolio migration in `supabase/migrations` to the Supabase project. Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in Render. Under Supabase Authentication → URL Configuration, set Site URL to the public dashboard URL. Supabase's default mail service supports testing with project team email addresses. Configure custom SMTP before inviting customers.

Open **Sign in to save across devices** and request a link. Open the link in the same browser that requested it. To transfer an existing guest portfolio, download its JSON backup as a guest and restore the file while signed in. Restoring replaces both portfolios for the current account.

Supabase magic links for the simulator return to `/paper`. Update the approved redirect allowlist before provider testing. Request a new link instead of reusing an old link to `/`. The paper portfolio and platform sign-ins are separate. The local launcher and browser tests disable inherited Supabase configuration.

The [portfolio sync guide](step-3e-sync.md) records the November 29, 2026 policy comparison. Run the [portfolio policy tests](../tests/test_supabase_policies.py) only against a disposable PostgreSQL instance.

## Early access, feedback and legal pages

Every page except the owner-only live pages shows a **Paper trading only — not financial advice** notice and links to `/terms`, `/privacy` and `/feedback`. The effective date of both legal pages is `LEGAL_EFFECTIVE` in `northsignal/research.py`. Change it with any material edit. Have a qualified reviewer check both drafts before selling subscriptions.

`northsignal/intake.py` saves early-access sign-ups and tester feedback to Supabase. Both forms post to this server, which checks the fields, ignores posts from other sites, catches bots with a hidden field, allows five submissions per client address per form every ten minutes, and sends one insert to `SUPABASE_URL/rest/v1/...` with `SUPABASE_PUBLISHABLE_KEY` (the same two settings `/paper` uses). Neither form reads the session or the account database. A repeat sign-up gets the same answer as a new one, so the form never reveals who is on the list. Without the two settings, or during a Supabase outage, the forms say they are offline and the feedback form keeps the message for another try.

Apply `supabase/migrations/20261201235000_add_waitlist_and_feedback.sql` to the Supabase project once. It adds `public.waitlist` and `public.feedback`. The publishable key can insert rows with the form's own columns and nothing else: it can't read, change or delete them, and a trigger refuses more than 20 new rows a minute per table (PostgREST answers HTTP 429). `tests/test_supabase_intake_policies.py` proves these rules on a disposable PostgreSQL. Read the rows in the Supabase dashboard under **Table Editor**.

Pages send `X-Robots-Tag: noindex, nofollow` and a matching meta tag, so the private beta stays out of search results while still giving link previews (description, Open Graph tags and `static/og-card.png`). Remove `ROBOTS` in `northsignal/__init__.py` and the meta tag in `templates/_head.html` when the site is ready to be indexed.

## Accounts and storage

`northsignal/auth.py` handles password hashing, signed HTTP-only cookies, CSRF tokens and database-backed throttling. The server checks Premium access on each restricted request. The account database stores password hashes, an account email, entitlement expiry, sandbox billing IDs and limited operational counters. The CLI trading journal, browser portfolios and optional Supabase portfolios remain separate from the platform account identity. The public paper simulator needs no private Coinbase credentials.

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

Run `python tests/mailersend_trial.py` for the [offline Sandbox rehearsal](mailersend-sandbox.md).
It uses a disposable local database and simulated requests. It accepts no arguments or credentials.
MailerSend Sandbox can send real messages. Obtain separate approval before provider setup or delivery.

For an explicitly approved provider test, use `NORTH_MAIL_MODE=mailersend`, `NORTH_MAIL_FROM` (a sender on the provider-approved domain) and `MAILERSEND_API_TOKEN` (send-email permission, supplied directly through the authorized secret store). Keep the default `off` until approval. Codespaces secrets do not automatically transfer to Render. Never paste tokens into source, logs or the UI. SMTP and local mailbox modes remain available; the API mode does not use SMTP settings.

The worker posts one plaintext account message to the fixed MailerSend HTTPS endpoint with TLS verification, a bounded timeout and redirects disabled. HTTP 202 with a nonempty message ID means the provider accepted the request, not that the recipient received it. A 202 without a message ID (for example, a suppressed recipient) or a network/HTTP failure leaves the job eligible for the existing retry policy. A paused message with an ID is already queued and is not resubmitted. The same code is reused on retry. No provider response body, token, recipient or code is emitted by the failure logger. Do not enable HTTP wire/debug logging in hosted environments.

Before hosted testing, verify a persistent migrated account database, a stable shared signing key, approved recipient/sender restrictions and a supported worker execution method on the existing plan. Both web and worker must share the same database and signing key. A hosted worker, database, plan upgrade, or production configuration needs separate approval. An API test accepting a message must be followed by confirmation of actual inbox delivery and account verification/reset; do not treat a provider acknowledgment or mocked tests as live acceptance.

## Private account storage (Phase 2D)

The optional `north_signal` PostgreSQL schema uses separate runtime and migration roles, verified TLS and a fail-closed database boundary. It is disabled by default. See [private storage proposal and runbook](phase-2d-private-storage.md) for provisioning, backup, migration and rollback gates. No hosted schema changes are included in deployment.

## Staged Supabase identity bridge (Phase 2C)

The optional bridge links an existing verified North Signal account to its verified Supabase identity through explicit password proof. It does not merge account records or automatically link by email. Both identity/Apple flags default off. See [Phase 2C identity design](phase-2c-identity.md) for security boundaries, the unapplied additive migration, limited session behavior, Apple preparation and required acceptance gates. Do not enable it in hosted production until the remaining identity and database gates are met. The Apple switch is built and off; [Phase 3D Apple Sign In](phase-3d-apple.md) has the hidden-email rules and the owner setup runbook (Apple Developer membership, Supabase provider, mail-sender registration, six-monthly secret rotation).

## Subscription and AI integrations

The planned private beta is free and invitation-only. Keep checkout disabled. The proposed founding prices are $0 for Free and a configurable $12.99 per month for Premium. See [invitation management and rollout](invitation-only-beta.md) for the two access switches, verification requirements, migration 0004, single-use codes and revocation. See [Step 4 commercial readiness](step-4-commercial-readiness.md) for the market-data review, access controls and deferred Stripe checks.

### Stripe sandbox

`northsignal/billing.py` implements hosted subscription Checkout, the customer portal and a signed webhook endpoint. Real charges are disabled in this build. For an approved sandbox integration test, configure `NORTH_STRIPE_TEST=1`, the test secret key, the endpoint signing secret, a test monthly USD Price, and the canonical public origin. Set `PREMIUM_MONTHLY_CENTS` to the Price's unit amount. Checkout verifies the currency, amount, monthly interval and test mode server-side. Configure a sandbox portal that supports cancellation. The account page links to the portal after the first checkout.

Register `POST /billing/webhook` in the test environment for `checkout.session.completed` and `customer.subscription.created`, `updated` and `deleted`. Subscription events trigger a fresh provider lookup. A redirect after checkout grants no entitlement. Replayed events are deduplicated and an active or trialing matching subscription grants access only through its current period. Canceled, past-due and unpaid subscriptions grant no access in this development policy. When changing the founding price, keep older qualifying test Price IDs in `STRIPE_TEST_PREVIOUS_PRICE_IDS` (comma-separated) and set the new checkout price separately. Existing subscriptions keep their contracted test price.

### OpenAI

`northsignal/ai.py` can explain synthetic reports. The web route and the provider adapter reject Coinbase-derived input before an OpenAI request. Only the selected synthetic instrument, time window, coverage and computed statistics go to the Responses API. Enable it only after approving provider usage and configuring `NORTH_AI_ENABLED=1`, `OPENAI_API_KEY`, and `OPENAI_MODEL`. A signed-in Premium user must choose **Generate AI explanation**. Limits are five attempts per account and fifty across the site per UTC day, with 350 maximum output tokens per request. Failed calls count toward the cap. Raw trade history, user email, browser portfolio data and payment IDs are excluded. Quantitative reports remain available on provider errors.
