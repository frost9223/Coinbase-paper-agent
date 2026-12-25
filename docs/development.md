# Local development

[Project overview](../README.md) · [Page map](#website-map) · [Testing](testing.md) · [Platform operations](platform.md)

Use the [sample-only demo](../README.md#run-the-development-version) for a first look. For paper trading, historical backtests, or testing a local account, follow the steps below.

## Run standard mode

Use a fresh terminal in the repository root with the sample-only and invitation switches unset. Standard mode can request public Coinbase prices. The paper simulator needs no private Coinbase credentials.

On macOS or Linux, create the environment once and activate it before starting the app.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-render.txt
python localdev.py
```

If you already installed the dependencies for the demo, activate the same environment and run only `python localdev.py`. On Windows, use `.\.venv\Scripts\python.exe localdev.py` after the [PowerShell setup](../README.md#run-the-development-version).

Open **http://127.0.0.1:5000**. In Codespaces, open port 5000 from the Ports tab using **Private** visibility. The launcher creates and migrates a local development database, binds to loopback and disables provider calls for billing and AI. Session signing uses a fresh random key at startup, so restarting signs out local users. Accounts persist in `instance/development.sqlite3`.

## Explore account features

To try the full research flow, register a disposable local account. With the server running, grant the account 24 hours of development access from a second terminal.

```sh
.venv/bin/python localdev.py --preview researcher@example.invalid
```

Replace the example email with the local account you created. Reopen AI Analytics or Strategy Lab and select **Coinbase history**. The preview command targets only the development SQLite database. The synthetic demo runs offline. Historical Coinbase reports and paper fills need a connection to Coinbase's public market data.

### Try email verification and recovery locally

Register, then open the newest `.eml` file in `instance/mailbox/` using your editor. Enter its code on **Account → Verify email**. To reset a password, select **Forgot your password?** on the sign-in page and use the separate recovery code from that same local inbox. Local development writes messages to disk and does not contact a mail provider. Keep those files private. Restarting the local server invalidates outstanding codes and sessions.

## Website map

The table describes standard mode. To preview the site without Coinbase paper data, run `NORTH_SAMPLE_ONLY=1 python localdev.py`. This keeps synthetic research and sign-in available while pausing the simulator, market feeds, historical reports, backtests and checkout. Use `NORTH_BETA_INVITE_ONLY=1` to require a verified invitation when data resumes. Turning both switches off restores public paper feeds. See [sample-only mode and rollback](step-4-commercial-readiness.md#sample-only-mode-while-permission-is-pending).

| Path | Purpose | Access |
| --- | --- | --- |
| `/` | Product demonstration, plan comparison and FAQ | Public |
| `/paper` | Paper portfolios, manual fills, strategy controls, limits, exits and backups | Public |
| `/backtest` | Configurable historical backtest and fills CSV | Public |
| `/analytics` | One-minute return volatility, close-to-close price change, peak-to-trough drawdown, candle coverage and chart | Public synthetic demo, Premium Coinbase history |
| `/strategy-lab` | SMA 5/20, 8/30, 12/40 and buy-and-hold over the same window | Public synthetic demo, Premium Coinbase history |
| `/pricing` | Free and Premium plans, plan comparison, pricing questions, optional test checkout and the early-access list | Public |
| `/terms`, `/privacy` | Terms of Use and Privacy Policy | Public |
| `/feedback` | Tester feedback form, saved to Supabase | Public |
| `/waitlist` | Early-access sign-up (POST from the home and pricing pages), saved to Supabase | Public |
| `/robots.txt` | Keeps crawlers off the price feeds; every page also sends `noindex` during the private beta | Public |
| `/register`, `/login`, `/account` | Email/password authentication and subscription access | Accounts require a signing key and migrated database |
| `/forgot-password`, `/reset-password` | Request and redeem an emailed recovery code | Requires configured account email |
| `/health` | Web service health check | Public |

**Existing portfolios.** The previous root dashboard is at `/paper`. Keep the same browser and exact site origin to access its IndexedDB database `coinbase-paper`, version 1, object store `portfolios`. The simulator also supports optional Supabase cloud storage. This is separate from platform accounts. Do not treat the two sign-ins as one identity. To move to a new domain or device, export the JSON backup on the original site and use the simulator's review-and-replace flow on the new one.

## How to interpret a report

In **AI Analytics**, choose **Synthetic demo**, **BTC-USD**, and **120 minutes**.
The [sample report](images/analytics-demo.png) shows a 2.43% price rise and a
1.54% maximum drawdown. Open **Strategy Lab** with the same settings to see
how much of that price change each simulated portfolio captured.

The [analytics module](../northsignal/analytics.py) uses the same simulation engine as the [backtester](../backtest.py). Each strategy starts with $1,000, uses a $100 entry budget including fees, and pays 0.6% per side. All strategies use the same 40-candle warm-up and zero slippage in Strategy Lab.

- **AI Analytics** measures drawdown from the price of the asset. Volatility uses only consecutive one-minute returns.
- **Strategy Lab** measures drawdown from each portfolio's equity. The buy-and-hold benchmark buys once with $100 and leaves $900 in cash.
- **Data quality** appears alongside each report as the UTC time range and available candle count. The app flags missing data and upstream failures. Synthetic candles are deterministic.

See the [paper trading guide](paper-trading.md) for how paper checks and historical fills differ.
