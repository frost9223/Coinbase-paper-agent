"""Compare historical paper strategy results with a buy-and-hold benchmark."""
import time
from base64 import b64encode
from csv import writer
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from io import StringIO

from flask import Blueprint, render_template, request, url_for

from agent import MINUTE, PRODUCTS, crossover, positive, public

backtest = Blueprint("backtest", __name__)
WINDOWS = ("60", "120", "240")
INTERVALS = {
    "60": ("1 minute", "ONE_MINUTE"),
    "300": ("5 minutes", "FIVE_MINUTE"),
    "900": ("15 minutes", "FIFTEEN_MINUTE"),
    "3600": ("1 hour", "ONE_HOUR"),
}
DEFAULT_FAST = 5
DEFAULT_SLOW = 20
MAX_FAST = 20
MAX_SLOW = 50
STARTING_CASH = Decimal("1000")
ORDER_BUDGET = Decimal("10")
FEE = Decimal("0.006")
CENT = Decimal("0.01")
MAX_SLIPPAGE_BPS = Decimal("500")
MAX_COOLDOWN_MINUTES = 1440


@lru_cache(maxsize=12)
def historical_prices(product, end, count, interval="60", warmup=DEFAULT_SLOW):
    step = int(interval)
    start = end - (count + warmup) * step
    response = public(f"/{product}/candles", start=start, end=end,
                      granularity=INTERVALS[interval][1], limit=count + warmup + 1)
    candles = {}
    for row in response["candles"]:
        timestamp = int(row["start"])
        if start <= timestamp < end:
            candles[timestamp] = positive(row["open"]), positive(row["close"])
    if not any(timestamp >= end - count * step for timestamp in candles):
        raise ValueError("No candles in the selected window")
    return tuple((timestamp, *candles[timestamp]) for timestamp in sorted(candles))


def historical_signal(prices, fast, slow):
    if (fast, slow) == (DEFAULT_FAST, DEFAULT_SLOW):
        return crossover(prices)
    previous = sum(prices[-fast - 1:-1]) * slow - sum(prices[:-1]) * fast
    current = sum(prices[-fast:]) * slow - sum(prices[-slow:]) * fast
    if previous <= 0 < current:
        return "BUY"
    if previous >= 0 > current:
        return "SELL"
    return "HOLD"


def simulate(prices, start, budget=ORDER_BUDGET, stop_loss=None, take_profit=None, step=MINUTE,
             slippage_bps=Decimal(0), fast=DEFAULT_FAST, slow=DEFAULT_SLOW, trailing_stop=None,
             cooldown_minutes=None, max_loss_percent=None):
    cash = STARTING_CASH
    units = Decimal(0)
    first = next(index for index, (timestamp, _, _) in enumerate(prices) if timestamp >= start)
    closes = [close for _, _, close in prices]
    pending = "HOLD"
    reason = "Crossover"
    entry = None
    last_sale = None
    trailing_peak = None
    fills = []
    equity_history = [(start, STARTING_CASH, STARTING_CASH)]
    buys = sells = wins = 0
    gain = loss = Decimal(0)
    peak = STARTING_CASH
    drawdown = Decimal(0)
    slippage = slippage_bps / 10_000
    buy_multiplier, sell_multiplier = 1 + slippage, 1 - slippage
    hold_entry = prices[first][1] * buy_multiplier
    hold_units = budget / (hold_entry * (1 + FEE))
    hold_cash = STARTING_CASH - budget
    hold_peak = STARTING_CASH
    hold_drawdown = Decimal(0)

    previous_timestamp = None
    consecutive = 0
    for index, (timestamp, opened, closed) in enumerate(prices):
        consecutive = consecutive + 1 if previous_timestamp == timestamp - step else 1
        previous_timestamp = timestamp
        if index < first:
            continue
        filled_units = Decimal(0)
        if pending == "BUY" and units == 0 and cash >= budget:
            cash -= budget
            fill_price = entry = opened * buy_multiplier
            trailing_peak = entry
            units = filled_units = budget / (fill_price * (1 + FEE))
            buys += 1
        elif pending == "SELL" and units > 0:
            filled_units = units
            fill_price = opened * sell_multiplier
            proceeds = units * fill_price * (1 - FEE)
            cash += proceeds
            closed_pnl = proceeds - budget
            if closed_pnl > 0:
                gain += closed_pnl
                wins += 1
            elif closed_pnl < 0:
                loss -= closed_pnl
            units = Decimal(0)
            entry = None
            trailing_peak = None
            last_sale = timestamp
            sells += 1
        if filled_units:
            fills.append({"time": datetime.fromtimestamp(timestamp, UTC), "side": pending,
                          "reason": reason, "units": filled_units, "price": fill_price})

        equity = cash + units * closed
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak * 100)
        hold_equity = hold_cash + hold_units * closed
        hold_peak = max(hold_peak, hold_equity)
        hold_drawdown = max(hold_drawdown, (hold_peak - hold_equity) / hold_peak * 100)
        equity_history.append((timestamp + step, equity, hold_equity))
        pending = historical_signal(closes[index - slow:index + 1], fast, slow) if consecutive > slow else "HOLD"
        reason = "Crossover"
        if entry is not None:
            trailing_peak = max(trailing_peak, closed)
            change = (closed - entry) / entry * 100
            if stop_loss is not None and change <= -stop_loss:
                pending, reason = "SELL", "Stop loss"
            elif take_profit is not None and change >= take_profit:
                pending, reason = "SELL", "Take profit"
            elif trailing_stop is not None and closed * 100 <= trailing_peak * (100 - trailing_stop):
                pending, reason = "SELL", "Trailing stop"
        elif pending == "BUY":
            loss_limit_reached = (max_loss_percent is not None and
                                  cash * 100 <= STARTING_CASH * (100 - max_loss_percent))
            cooling_down = (cooldown_minutes is not None and last_sale is not None and
                            timestamp + step < last_sale + cooldown_minutes * MINUTE)
            if loss_limit_reached or cooling_down:
                pending = "HOLD"

    return {
        "candles": len(prices) - first,
        "equity": equity,
        "equity_history": equity_history,
        "pnl": equity - STARTING_CASH,
        "drawdown": drawdown,
        "buys": buys,
        "sells": sells,
        "realized_pnl": gain - loss,
        "win_rate": Decimal(wins * 100) / sells if sells else None,
        "profit_factor": gain / loss if loss else None,
        "fills": fills,
        "hold_equity": hold_equity,
        "hold_pnl": hold_equity - STARTING_CASH,
        "hold_drawdown": hold_drawdown,
    }


def fills_csv(fills, product, step, fast=DEFAULT_FAST, slow=DEFAULT_SLOW, slippage_bps=Decimal(0)):
    output = StringIO(newline="")
    rows = writer(output)
    rows.writerow(("timestamp_utc", "product", "candle_minutes", "side", "reason", "units", "price_usd",
                   "fast_sma_period", "slow_sma_period", "slippage_bps"))
    for fill in fills:
        rows.writerow((fill["time"].isoformat(), product, step // MINUTE, fill["side"], fill["reason"],
                       format(fill["units"], "f"), format(fill["price"], "f"), fast, slow, slippage_bps))
    return b64encode(output.getvalue().encode("utf-8")).decode("ascii")


def read_amount(raw, name, maximum=None, optional=False, *, minimum=CENT):
    raw = raw.strip()
    if not raw and optional:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"Enter a valid {name}.") from exc
    if not value.is_finite() or value < minimum or (maximum is not None and value > maximum):
        upper = f" and at most {maximum}" if maximum is not None else ""
        raise ValueError(f"Enter a {name} of at least {minimum}{upper}.")
    if value.as_tuple().exponent < -2:
        raise ValueError(f"Use at most two decimal places for the {name}.")
    return value


def read_period(raw, name, minimum, maximum):
    message = f"Enter a whole number from {minimum} to {maximum} for the {name}."
    try:
        period = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(message) from exc
    if period.is_finite() and minimum <= period <= maximum and period == period.to_integral_value():
        return int(period)
    raise ValueError(message)


def read_window_end(raw, step, now):
    # Allow the provider one minute to publish a completed candle.
    latest = (now - MINUTE) // step * step
    if not raw:
        return latest
    try:
        selected = datetime.strptime(raw, "%Y-%m-%dT%H:%M").replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValueError("Enter a valid UTC end date and time.") from exc
    timestamp = int(selected.timestamp())
    if timestamp > now:
        raise ValueError("The UTC end time cannot be in the future.")
    return min(timestamp // step * step, latest)


@backtest.route("/backtest", methods=["GET", "POST"])
def index():
    params = request.form if request.method == "POST" else request.args
    product = params.get("product", PRODUCTS[0])
    window = params.get("window", "240")
    interval = params.get("interval", "60")
    end_text = params.get("end", "")
    budget_text = params.get("budget", str(ORDER_BUDGET))
    stop_text = params.get("stop_loss", "")
    profit_text = params.get("take_profit", "")
    trailing_text = params.get("trailing_stop", "")
    cooldown_text = params.get("cooldown_minutes", "")
    max_loss_text = params.get("max_loss_percent", "")
    slippage_text = params.get("slippage_bps", "0")
    fast_text = params.get("fast_period", str(DEFAULT_FAST))
    slow_text = params.get("slow_period", str(DEFAULT_SLOW))
    compare_default = params.get("compare_default") == "1"
    result = error = period = export = permalink = None
    comparison = comparison_message = None
    strategy = None
    status = 200

    if request.method == "POST" or request.args.get("run") == "1":
        if product not in PRODUCTS or window not in WINDOWS or interval not in INTERVALS:
            error = "Choose one of the listed pairs, candle intervals, and time windows."
            status = 400
        else:
            try:
                budget = read_amount(budget_text, "buy amount", STARTING_CASH)
                stop_loss = read_amount(stop_text, "stop-loss percentage", Decimal("99.99"), optional=True)
                take_profit = read_amount(profit_text, "take-profit percentage", optional=True)
                trailing_stop = read_amount(trailing_text, "trailing-stop percentage", Decimal("99.99"), optional=True)
                cooldown_minutes = (read_period(cooldown_text, "buy cooldown in minutes", 1, MAX_COOLDOWN_MINUTES)
                                    if cooldown_text.strip() else None)
                max_loss_percent = read_amount(max_loss_text, "maximum portfolio loss percentage", Decimal("99.99"),
                                               optional=True)
                slippage_bps = read_amount(slippage_text, "slippage amount in basis points", MAX_SLIPPAGE_BPS,
                                           optional=True, minimum=Decimal(0)) or Decimal(0)
                fast = read_period(fast_text, "fast SMA period", 2, MAX_FAST)
                slow = read_period(slow_text, "slow SMA period", 3, MAX_SLOW)
                if fast >= slow:
                    raise ValueError("The slow SMA period must be longer than the fast SMA period.")
                step = int(interval)
                count = int(window)
                end = read_window_end(end_text, step, int(time.time()))
                start = end - count * step
                if start < 0:
                    raise ValueError("Choose a later UTC end time for this window.")
            except ValueError as exc:
                error = str(exc)
                status = 400
            else:
                warmup = max(slow, DEFAULT_SLOW) if compare_default else slow
                try:
                    prices = historical_prices(product, end, count, interval, warmup)
                except (OSError, ValueError, KeyError, TypeError):
                    error = "Coinbase did not return usable candles. Try again shortly."
                    status = 503
                else:
                    settings = {"budget": budget, "stop_loss": stop_loss, "take_profit": take_profit,
                                "step": step, "slippage_bps": slippage_bps, "trailing_stop": trailing_stop,
                                "cooldown_minutes": cooldown_minutes, "max_loss_percent": max_loss_percent}
                    result = simulate(prices, start, fast=fast, slow=slow, **settings)
                    if compare_default:
                        if (fast, slow) == (DEFAULT_FAST, DEFAULT_SLOW):
                            comparison_message = "The selected SMA periods already match 5/20. Both runs would be identical."
                        else:
                            comparison = simulate(prices, start, **settings)
                            if result["fills"] == comparison["fills"]:
                                comparison_message = ("Both strategies produced the same fills in this window." if result["fills"]
                                                      else "Neither strategy opened a position in this window.")
                    strategy = (fast, slow, slippage_bps)
                    period = tuple(datetime.fromtimestamp(t, UTC).strftime("%b %d, %Y %H:%M UTC")
                                   for t in (start, end))
                    aligned_end = datetime.fromtimestamp(end, UTC).strftime("%Y-%m-%dT%H:%M")
                    if end_text:
                        end_text = aligned_end
                    permalink = url_for(".index", run=1, product=product, interval=interval, window=window,
                                         end=aligned_end, budget=budget, stop_loss=stop_loss,
                                         take_profit=take_profit, trailing_stop=trailing_stop,
                                         cooldown_minutes=cooldown_minutes, max_loss_percent=max_loss_percent,
                                         slippage_bps=slippage_bps, fast_period=fast, slow_period=slow,
                                         compare_default=1 if compare_default else None)
                    if result["fills"]:
                        export = fills_csv(result["fills"], product, step, fast, slow, slippage_bps)

    return render_template("backtest.html", products=PRODUCTS, windows=WINDOWS, product=product,
                           window=window, end=end_text, budget=budget_text, stop_loss=stop_text, take_profit=profit_text,
                           trailing_stop=trailing_text, compare_default=compare_default, comparison=comparison,
                           cooldown_minutes=cooldown_text, max_cooldown=MAX_COOLDOWN_MINUTES, max_loss_percent=max_loss_text,
                           comparison_message=comparison_message,
                           slippage=slippage_text, max_slippage=MAX_SLIPPAGE_BPS,
                           fast=fast_text, slow=slow_text, max_fast=MAX_FAST, max_slow=MAX_SLOW, strategy=strategy,
                           intervals=INTERVALS, interval=interval, result=result, error=error, period=period,
                           export=export, permalink=permalink), status
