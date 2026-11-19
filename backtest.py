"""Compare historical paper strategy results with a buy-and-hold benchmark."""
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from flask import Blueprint, render_template, request

from agent import MINUTE, PRODUCTS, crossover, positive, public

backtest = Blueprint("backtest", __name__)
WINDOWS = {"60": "1 hour", "120": "2 hours", "240": "4 hours"}
WARMUP = 20
STARTING_CASH = Decimal("1000")
ORDER_BUDGET = Decimal("10")
FEE = Decimal("0.006")
CENT = Decimal("0.01")


@lru_cache(maxsize=12)
def historical_prices(product, end, count):
    start = end - (count + WARMUP) * MINUTE
    response = public(f"/{product}/candles", start=start, end=end,
                      granularity="ONE_MINUTE", limit=count + WARMUP + 1)
    candles = {}
    for row in response["candles"]:
        timestamp = int(row["start"])
        if start <= timestamp < end:
            candles[timestamp] = positive(row["open"]), positive(row["close"])
    if not any(timestamp >= end - count * MINUTE for timestamp in candles):
        raise ValueError("No candles in the selected window")
    return tuple((timestamp, *candles[timestamp]) for timestamp in sorted(candles))


def simulate(prices, start, budget=ORDER_BUDGET, stop_loss=None, take_profit=None):
    cash = STARTING_CASH
    units = Decimal(0)
    first = next(index for index, (timestamp, _, _) in enumerate(prices) if timestamp >= start)
    closes = [close for _, _, close in prices]
    pending = "HOLD"
    reason = "Crossover"
    entry = None
    fills = []
    buys = sells = 0
    peak = STARTING_CASH
    drawdown = Decimal(0)
    hold_units = budget / (prices[first][1] * (1 + FEE))
    hold_cash = STARTING_CASH - budget
    hold_peak = STARTING_CASH
    hold_drawdown = Decimal(0)

    previous_timestamp = None
    consecutive = 0
    for index, (timestamp, opened, closed) in enumerate(prices):
        consecutive = consecutive + 1 if previous_timestamp == timestamp - MINUTE else 1
        previous_timestamp = timestamp
        if index < first:
            continue
        filled_units = Decimal(0)
        if pending == "BUY" and units == 0 and cash >= budget:
            cash -= budget
            entry = opened
            units = filled_units = budget / (opened * (1 + FEE))
            buys += 1
        elif pending == "SELL" and units > 0:
            filled_units = units
            cash += units * opened * (1 - FEE)
            units = Decimal(0)
            entry = None
            sells += 1
        if filled_units:
            fills.append({"time": datetime.fromtimestamp(timestamp, UTC), "side": pending,
                          "reason": reason, "units": filled_units, "price": opened})

        equity = cash + units * closed
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak * 100)
        hold_equity = hold_cash + hold_units * closed
        hold_peak = max(hold_peak, hold_equity)
        hold_drawdown = max(hold_drawdown, (hold_peak - hold_equity) / hold_peak * 100)
        pending = crossover(closes[index - WARMUP:index + 1]) if consecutive > WARMUP else "HOLD"
        reason = "Crossover"
        if entry is not None:
            change = (closed - entry) / entry * 100
            if stop_loss is not None and change <= -stop_loss:
                pending, reason = "SELL", "Stop loss"
            elif take_profit is not None and change >= take_profit:
                pending, reason = "SELL", "Take profit"

    return {
        "candles": len(prices) - first,
        "equity": equity,
        "pnl": equity - STARTING_CASH,
        "drawdown": drawdown,
        "buys": buys,
        "sells": sells,
        "fills": fills,
        "hold_equity": hold_equity,
        "hold_pnl": hold_equity - STARTING_CASH,
        "hold_drawdown": hold_drawdown,
    }


def read_amount(raw, name, maximum=None, optional=False):
    raw = raw.strip()
    if not raw and optional:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"Enter a valid {name}.") from exc
    if not value.is_finite() or value < CENT or (maximum is not None and value > maximum):
        upper = f" and at most {maximum}" if maximum is not None else ""
        raise ValueError(f"Enter a {name} of at least 0.01{upper}.")
    if value.as_tuple().exponent < -2:
        raise ValueError(f"Use at most two decimal places for the {name}.")
    return value


@backtest.route("/backtest", methods=["GET", "POST"])
def index():
    product = request.form.get("product", PRODUCTS[0])
    window = request.form.get("window", "240")
    budget_text = request.form.get("budget", str(ORDER_BUDGET))
    stop_text = request.form.get("stop_loss", "")
    profit_text = request.form.get("take_profit", "")
    result = error = period = None
    status = 200

    if request.method == "POST":
        if product not in PRODUCTS or window not in WINDOWS:
            error = "Choose one of the listed pairs and time windows."
            status = 400
        else:
            try:
                budget = read_amount(budget_text, "buy amount", STARTING_CASH)
                stop_loss = read_amount(stop_text, "stop-loss percentage", Decimal("99.99"), optional=True)
                take_profit = read_amount(profit_text, "take-profit percentage", optional=True)
            except ValueError as exc:
                error = str(exc)
                status = 400
            else:
                # Leave a completed minute for Coinbase to publish the most recent candle.
                end = (int(time.time()) // MINUTE - 1) * MINUTE
                count = int(window)
                start = end - count * MINUTE
                try:
                    prices = historical_prices(product, end, count)
                except (OSError, ValueError, KeyError, TypeError):
                    error = "Coinbase did not return usable candles. Try again shortly."
                    status = 503
                else:
                    result = simulate(prices, start, budget, stop_loss, take_profit)
                    period = tuple(datetime.fromtimestamp(t, UTC).strftime("%b %d, %Y %H:%M UTC")
                                   for t in (start, end))

    return render_template("backtest.html", products=PRODUCTS, windows=WINDOWS, product=product,
                           window=window, budget=budget_text, stop_loss=stop_text, take_profit=profit_text,
                           result=result, error=error, period=period), status
