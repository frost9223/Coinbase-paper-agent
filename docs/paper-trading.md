# Paper trading in the browser

[Back to the README](../README.md)

Open **Paper trading** at `/paper` to practice with BTC-USD or ETH-USD.
Each pair starts with **$1,000 in simulated cash** and supports one open
position. The simulator uses public Coinbase prices and charges a simulated
**0.6% fee on each buy and sell**. You need JavaScript and an internet
connection. No Coinbase API key or real funds are required.

For the full simulator, [run standard mode](development.md#run-standard-mode).
In sample-only mode, paper trading and historical backtests are paused.
You can still explore synthetic data in **AI Analytics** and **Strategy Lab**.

[First trade](#make-a-manual-trade) · [Paper checks](#run-a-paper-check) ·
[Strategy](#set-up-a-strategy) · [Limit orders](#queue-a-limit-order) ·
[Results](#review-results-and-export-data) · [Backtests](#replay-a-historical-window) ·
[Backups](#back-up-or-move-your-portfolios)

## Make a manual trade

1. Choose a **Trading pair**. Select **Refresh chart** to see recent prices
   without processing a paper trade.
2. Enter a **Paper buy amount (USD)**. The default is $10, including the buy
   fee. Select **Paper Buy** to open a position. With the default amount,
   your first purchase leaves $990 in simulated cash.
3. To sell, choose 25%, 50%, 75%, or 100% of your remaining position under
   **Position to sell**, then select **Paper Sell**.
4. Expand the entry under **Paper trades** to see its gross value, fee, and
   net change in cash.

Manual orders work independently of the strategy signal. Estimates use the
last checked price to show units, fees, and purchase cost or net sale proceeds.
The simulator fills the trade at the latest completed one-minute candle's
closing price, which may have changed since the estimate.

## Run a paper check

**Run paper check** evaluates the selected pair once. **Check both pairs**
evaluates BTC-USD and ETH-USD once each. A check can trigger a simulated
trade. Rechecking a candle with an already processed signal won't repeat
that trade.

When multiple conditions apply, the simulator checks them in this order.

1. Saved exit rules
2. Pending limit orders
3. Moving-average crossover trades

For recurring checks, choose one or both pairs under **Auto-check pairs** and
enable **Auto paper checks**. The page checks every 30 seconds while visible.
It shows the last completed check, the next scheduled check, and any feed
errors for this session. Supported browsers also offer **Keep screen awake
during auto checks**.

**Reloading turns auto checks off.** The browser skips missed candles and
price moves between closes. The [terminal agent](agent.md#paper-trading) supports continuous
paper trading and has its own journal.

### Watch prices without trading

Use **Refresh chart** to inspect candles, volume when available, data coverage,
and the latest close time. The browser remembers your pair, chart range, and
choice of line or candlestick view.

**Price watch** refreshes both pairs independently of paper checks. Refresh
once or enable updates every minute while the page is visible. Each saved
target triggers an in-page alert once. **Save targets** replaces and rearms
both levels for that pair. Targets stay in this browser outside portfolio
backups.

## Set up a strategy

Under **Paper strategy settings**, choose a buy amount (default $10) and
two simple moving average (SMA) periods. Select **Save strategy settings**
for the current pair. To copy settings, select **Load other pair’s settings**,
review the values, then save.

The chart and strategy use the same one-minute closes. The default fast and
slow averages cover 5 and 20 candles. When the fast average crosses above
the slow average, the strategy signals a buy. Crossing below signals a sell.
The market panel explains the latest signal.

- Set the fast period to 2–20 candles and the slow period to a larger value,
  up to 50. Changing periods clears the old signal and keeps the last
  portfolio valuation. Older portfolios start at 5/20. The terminal agent
  keeps its original 5/20 strategy.
- A signal requires one more consecutive candle than the slow period,
  or 21 candles for 5/20. If only the latest close is available, the
  simulator can still process manual trades, exits, and limit orders.
- To observe signals without crossover trades, turn off **Allow strategy
  buys and sells** and save. Manual trades and saved exit rules remain active.

### Optional entry limits

**Entry cooldown** blocks new crossover buys for a chosen number of minutes
after a sale. **Maximum strategy loss** blocks them when the pair has no open
position and its cash has fallen by the chosen percentage from $1,000.
Both settings leave manual trades, queued orders, and exits available.

### Optional exit rules

Save rules separately for each pair. Leave a field blank to turn that rule off.

- **Stop loss** and **Take profit** measure the percentage move from the
  simulated entry price before fees.
- **Trailing stop** measures the drop from the highest checked close since
  entry. Older positions start tracking from their saved entry and latest
  recorded price.

When a later checked close reaches a threshold, the simulator sells the
entire remaining position at that close and records the reason. The fill
price can differ from the threshold. A price that crosses the threshold
during a candle and recovers before the close won't trigger an exit.

## Queue a limit order

Under **Paper limit order**, open **Queue a limit order**. Choose a side,
enter a limit price, and set a dollar amount for a buy or a percentage of
your position for a sell. Choose no expiration, 15 minutes, 1 hour, or
4 hours, then select **Queue paper limit**.

Each pair can have one pending order. On a later paper check, a buy fills
at or below the limit and a sell fills at or above it. The checked closing
price and usual fee apply. Another fill for that pair cancels the order.

Use **Edit limit order** to change the order or **Cancel limit order** to
remove it. Saving an edit starts a new order window. If the checked candle
closes at or after expiration, the order expires before it can fill.

## Review results and export data

The pair cards compare the latest saved equity and profit or loss (P/L).
**Total P/L** equals cash plus the value of remaining units at the last
checked close, minus the initial $1,000.

- **Realized P/L** covers units sold. **Unrealized P/L** values remaining
  units before any future sell fee. The open position shows its remaining
  cost including fees and the break-even price after a simulated sell fee.
- The **equity chart** retains up to 720 points. Ranges end at the latest
  recorded timestamp. Drawdown is the largest peak-to-trough drop among
  the selected points.
- **Paper trades** shows the latest 20 fills. Filter by side, source, or
  date, then use **Show more trades** for earlier entries. Trade analytics
  summarize volume, fees, and results for fully closed positions.
- The **Closed-position journal** groups partial sales into one completed
  position with its entry and final exit candles, time held, result after
  fees, and final exit reason.

| Export for the selected pair | Contents |
| --- | --- |
| **Download trades CSV** | All recorded fills, including gross value, fees, and net cash changes, regardless of filters |
| **Download equity CSV** | All retained equity points |
| **Download closed positions CSV** | All fully closed positions with partial sales combined |

## Replay a historical window

Open **Historical backtest** at `/backtest` to compare a strategy with
buy-and-hold in a separate simulated account. A replay leaves your saved
portfolio and dashboard settings unchanged.

1. Start with a fresh form or select **Backtest saved settings** from the
   paper dashboard. This prefills the buy amount, SMA periods, exit rules,
   cooldown, and loss limit without starting a run.
2. Choose 1-, 5-, 15-, or 60-minute candles and a window length. Leave
   **Window end (UTC)** blank for recent candles or enter a time to replay
   a particular window. The end rounds down to a completed candle boundary.
3. Adjust the buy budget, SMA periods, stop loss, take profit, trailing stop,
   and optional slippage. Ten basis points of slippage raises simulated buy
   prices and lowers simulated sell prices by 0.10%.
4. Select **Compare with 5/20 SMA** to include the default crossover on the
   same candles with the same fees, slippage, and exit rules. Select
   **Run backtest**.

Historical strategy fills use the next available candle's opening price,
adjusted for slippage. Results depend on the chosen interval. Compare equity
over time and review closed trades with fees on both sides. Select
**Download fills CSV** to save the simulated trades.

**Open this run link** reruns the simulation using Coinbase history, the
aligned end time, and the same strategy, cost, and exit settings. The link
contains no saved portfolio data.

## Back up or move your portfolios

Guest balances and trades persist across reloads in the same browser.
Clearing site data resets them. Before clearing data or changing devices,
open **Portfolio backup** and select **Download backup**. The JSON file
includes both portfolios, trades, equity history, settings, and pending
limit orders.

To restore, first back up the destination's current portfolios. Choose the
JSON file under **Backup file**, review the balances, then select
**Replace paper portfolios**. This replaces both portfolios and turns off
auto checks.
