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
