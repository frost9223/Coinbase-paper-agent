# Coinbase Advanced Trade terminal agent

[Project overview](../README.md) · [Browser simulator](paper-trading.md) · [Recovery](#recovery)

The terminal agent defaults to paper trading and uses a separate journal from the browser simulator. For a synthetic example without any market requests, use the [local web demo](../README.md#run-the-development-version).

Python 3.11 or newer. Run from a terminal in the repository root, including a GitHub Codespace. The agent polls Coinbase for recent completed one-minute candles on BTC-USD or ETH-USD. A crossover of the five- and twenty-candle simple moving averages produces a buy or sell signal. This is an example rule with no backtested performance claim.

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

**Owner operations only.** The following tools can place real orders. Leave them disabled when contributing, running tests, or exploring the paper simulator.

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
